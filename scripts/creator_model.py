"""
Country-level next-upload model for the creator predictor (PyTorch).

Trunk: the same decoder-only transformer as before -- country tokens, creator
embedding at every position, sentence embeddings and per-upload numeric
features, causal attention over the last CONTEXT uploads.

Head: replaces the 19-way region softmax with a distribution over every
country.

  P(stay)      = sigmoid(stay_head(h))  -- explicit, so persistence is a floor
  P(move to c) = P(move) * softmax over c != current of
                   sum_k (coef_k + coef_head(h)_k) * phi_k(c)   travel structure
                 + <out_proj(h), E[c]>                          learned affinity
                 + pop_c                                        popularity prior

phi(c) are the creator's past visits to c (count, ever-visited), visits in the
current window, great-circle distance from the current country (linear and a
short-range bump), same-region, how often OTHER creators moved from the current
country to c, and whether the latest uploads' own text names c (the last two
come in as cand_feats, computed in Python and shipped precomputed to the page).
Their weights are shared, plus each creator's own offsets (its travel style),
both fitted as a conditional logit on the training moves before the rest of
the model trains (warm_start_move), plus per-example corrections from the
trunk. Country embeddings are
shared between input and output and carry a geographic component (position on
the sphere + region), so a country the corpus barely covers still sits near
its neighbours.

Emits log-probabilities over the vocabulary; softmax(log p) == p, so the page
can treat them as logits.
"""
import math

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

import creator_geo as G
from creator_features import (C, CONTEXT, N_CAND, NUM_FEATURES, REGION_ONEHOT, REGIONS,
                              UNK, VOCAB, cand_array, training_weights)

N_PHI = 9
# Starting point for the move weights, refitted on the training moves by
# warm_start_move(): log past visits, ever visited, visits in the window,
# distance per 1000 km, short-range bump, same region, how often OTHER creators
# moved from the current country to c (log), named in the latest upload's text,
# named in the last 3 uploads' text.
INIT_COEF = [0.35, -0.2, 0.6, -0.12, 1.3, 0.75, 0.3, 1.0, 1.2]
MOVE_L2 = 30.0       # pull of each creator's own move weights toward the shared ones
POP_SCALE = 0.675


def _unit_vectors():
    u = np.zeros((C, 3), dtype=np.float32)
    for i, c in enumerate(VOCAB):
        if i == UNK:
            continue
        lat, lon = (math.radians(x) for x in G.rep_point(c))
        u[i] = (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))
    return u


def _geo_features():
    """Position on the unit sphere + region one-hot; UNK is all zeros."""
    return np.concatenate([_unit_vectors(), REGION_ONEHOT], axis=1).astype(np.float32)


class UnifiedCreatorPredictor(nn.Module):
    def __init__(self, num_creators, pop_init, creator_stay_logits, sem_dim=384, d_model=64,
                 n_heads=4, n_layers=2, dropout=0.3):
        super().__init__()
        geo = _geo_features()
        self.loc_emb = nn.Embedding(C, d_model)
        nn.init.normal_(self.loc_emb.weight, std=0.02)
        self.geo_proj = nn.Linear(geo.shape[1], d_model, bias=False)
        self.creator_emb = nn.Embedding(num_creators, d_model)
        self.pos_emb = nn.Embedding(CONTEXT, d_model)
        self.sem_proj = nn.Linear(sem_dim, d_model)
        self.num_proj = nn.Linear(NUM_FEATURES, d_model)
        self.in_drop = nn.Dropout(dropout)
        block = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=n_heads, dim_feedforward=4 * d_model,
            dropout=dropout, batch_first=True, norm_first=True, activation="gelu")
        self.blocks = nn.TransformerEncoder(block, num_layers=n_layers,
                                            enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d_model)

        # P(stay): the trunk's say plus direct paths that a few epochs can
        # fit -- the creator's own stay rate, the latest upload's features
        # (dwell, days in country, gap, how often the channel stayed lately,
        # countries among its last 10 uploads, title cues such as "Part 2" or
        # "leaving"), how often the creator has been in the current country,
        # and whether it is their most-visited country.
        self.stay_head = nn.Linear(d_model, 1)
        nn.init.zeros_(self.stay_head.weight)
        nn.init.zeros_(self.stay_head.bias)
        self.creator_stay = nn.Embedding(num_creators, 1)
        with torch.no_grad():
            self.creator_stay.weight.copy_(torch.as_tensor(creator_stay_logits,
                                                           dtype=torch.float32).view(-1, 1))
        self.stay_lin = nn.Linear(NUM_FEATURES, 1, bias=False)
        nn.init.zeros_(self.stay_lin.weight)
        self.stay_hist = nn.Parameter(torch.zeros(()))
        self.stay_home = nn.Parameter(torch.zeros(()))
        self.coef = nn.Parameter(torch.tensor(INIT_COEF, dtype=torch.float32))
        # Each creator's own move weights (style), as offsets from the shared
        # ones; fitted with shrinkage by warm_start_move().
        self.creator_coef = nn.Embedding(num_creators, N_PHI)
        nn.init.zeros_(self.creator_coef.weight)
        self.coef_head = nn.Linear(d_model, N_PHI)
        nn.init.zeros_(self.coef_head.weight)
        nn.init.zeros_(self.coef_head.bias)
        self.out_proj = nn.Linear(d_model, d_model, bias=False)
        nn.init.normal_(self.out_proj.weight, std=0.02)
        self.pop = nn.Parameter(torch.as_tensor(pop_init, dtype=torch.float32))
        self.gap_head = nn.Linear(d_model, 1)

        # Finite rather than -inf: ONNX softmax handles a large negative
        # cleanly, and the causal diagonal is always unmasked.
        self.register_buffer("causal", torch.triu(torch.full((CONTEXT, CONTEXT), -1.0e4), 1))
        self.register_buffer("geo_feats", torch.from_numpy(geo))
        self.register_buffer("unit", torch.from_numpy(_unit_vectors()))
        self.register_buffer("region_onehot", torch.from_numpy(REGION_ONEHOT))
        self.register_buffer("arange_c", torch.arange(C))
        self.register_buffer("pos1", torch.arange(1, CONTEXT + 1, dtype=torch.float32))

    def country_table(self):
        return self.loc_emb.weight + self.geo_proj(self.geo_feats)

    def move_inputs(self, loc_ids, hist_counts, cand_feats):
        """Current country and the per-candidate features phi (B, C, N_PHI)."""
        known = (loc_ids != UNK).float()
        last = (known * self.pos1).argmax(-1, keepdim=True)
        cur = loc_ids.gather(1, last).squeeze(1)                       # (B,)
        cur_known = (cur != UNK).float().unsqueeze(1)                  # (B, 1)
        is_cur = self.arange_c.unsqueeze(0) == cur.unsqueeze(1)        # (B, C)
        ctx = (loc_ids.unsqueeze(-1) == self.arange_c).float().sum(1)  # (B, C)
        u_cur = self.unit[cur]
        chord = (u_cur.unsqueeze(1) - self.unit.unsqueeze(0)).pow(2).sum(-1).sqrt()
        dist_km = 12742.0 * torch.asin((chord * 0.5).clamp(0.0, 1.0))
        same_reg = (self.region_onehot[cur].unsqueeze(1) * self.region_onehot.unsqueeze(0)).sum(-1)
        phi = torch.stack([
            torch.log(hist_counts + 1.0),
            (hist_counts > 0).float(),
            torch.log(ctx + 1.0),
            dist_km * 0.001 * cur_known,
            torch.exp(dist_km * (-1.0 / 800.0)) * cur_known,
            same_reg * cur_known,
            torch.log(cand_feats[..., 2] + 1.0) * cur_known,
            cand_feats[..., 0],
            cand_feats[..., 1],
        ], dim=-1)                                                     # (B, C, K)
        return phi, cur, cur_known, is_cur

    def forward(self, creator_ids, loc_ids, semantics, num_feats, hist_counts, cand_feats):
        E = self.country_table()                                       # (C, d)
        pos = torch.arange(loc_ids.shape[1], device=loc_ids.device).unsqueeze(0)
        x = (E[loc_ids]
             + self.creator_emb(creator_ids).unsqueeze(1)
             + self.pos_emb(pos)
             + self.sem_proj(semantics)
             + self.num_proj(num_feats))
        x = self.blocks(self.in_drop(x), mask=self.causal)
        h = self.norm(x[:, -1])                                        # (B, d)

        # Current country: the last known one in the window (UNK if none).
        phi, cur, cur_known, is_cur = self.move_inputs(loc_ids, hist_counts, cand_feats)
        coef = self.coef + self.creator_coef(creator_ids) + self.coef_head(h)   # (B, K)
        move = ((phi * coef.unsqueeze(1)).sum(-1)
                + self.out_proj(h) @ E.t()
                + self.pop)
        invalid = is_cur | (self.arange_c == UNK).unsqueeze(0)
        move = move.masked_fill(invalid, -1.0e4)

        hist_cur = hist_counts.gather(1, cur.unsqueeze(1))                 # (B, 1)
        home = hist_counts.argmax(-1, keepdim=True)
        is_home = (home == cur.unsqueeze(1)).float() * cur_known
        stay_logit = (self.stay_head(h)
                      + self.creator_stay(creator_ids)
                      + self.stay_lin(num_feats[:, -1])
                      + self.stay_hist * torch.log(hist_cur + 1.0)
                      + self.stay_home * is_home)
        # Clamped so log-sigmoid is finite in every runtime; with no known
        # current country, staying is impossible.
        stay_logit = (stay_logit - 60.0 * (1.0 - cur_known)).clamp(-30.0, 30.0)
        log_stay = F.logsigmoid(stay_logit)                            # (B, 1)
        log_move = F.logsigmoid(-stay_logit) + F.log_softmax(move, dim=-1)
        log_probs = torch.where(is_cur, log_stay.expand_as(log_move), log_move)
        return log_probs, self.gap_head(h).squeeze(-1)


def to_tensors(rows):
    return {
        "creator": torch.tensor([r["creator"] for r in rows], dtype=torch.long),
        "locs": torch.tensor([r["locs"] for r in rows], dtype=torch.long),
        "sem_idx": torch.tensor([r["sem_idx"] for r in rows], dtype=torch.long),
        "num": torch.tensor(np.array([r["num"] for r in rows]), dtype=torch.float32),
        "hist": torch.tensor(np.array([r["hist"] for r in rows]), dtype=torch.float32),
        "cand": torch.from_numpy(cand_array(rows)),
        "y": torch.tensor([r["y"] for r in rows], dtype=torch.long),
        "y_gap": torch.tensor([r["y_gap"] for r in rows], dtype=torch.float32),
    }


def _forward(model, T, sel, emb):
    return model(T["creator"][sel], T["locs"][sel], emb[T["sem_idx"][sel]],
                 T["num"][sel], T["hist"][sel], T["cand"][sel])


def predict(model, rows, emb, batch=512):
    """(probabilities (n, C) as numpy, predicted days to next upload (n,))."""
    T = to_tensors(rows)
    model.eval()
    probs, gaps = [], []
    with torch.no_grad():
        for i in range(0, len(rows), batch):
            sel = torch.arange(i, min(len(rows), i + batch))
            lp, g = _forward(model, T, sel, emb)
            probs.append(lp.exp().numpy())
            gaps.append(torch.expm1(g).numpy())
    return np.concatenate(probs), np.concatenate(gaps)


def pop_init_from(rows):
    cnt = np.bincount([r["y"] for r in rows if r["y"] != UNK], minlength=C).astype(np.float64)
    pop = POP_SCALE * np.log(cnt + 1.0)
    pop[UNK] = 0.0
    return (pop - pop[1:].mean()).astype(np.float32)


def creator_stay_logits_from(rows, num_creators):
    """Each creator's stay rate in the training rows, shrunk toward 0.7."""
    stay, tot = np.full(num_creators, 7.0), np.full(num_creators, 10.0)
    for r in rows:
        if r["y"] != UNK and r["cur"] != UNK:
            stay[r["creator"]] += r["y"] == r["cur"]
            tot[r["creator"]] += 1
    p = np.clip(stay / tot, 0.05, 0.95)
    return np.log(p / (1 - p)).astype(np.float32)


def warm_start_stay(model, rows, num_creators, halflife_days, l2=1e-2, balance=None):
    """Fit the stay logit's direct paths as a logistic regression on the
    training rows (same features the model uses, the trunk term left at
    zero) and copy the solution in. Early stopping keeps the full model to a
    few epochs, which is too few to learn these from scratch."""
    rows = [r for r in rows if r["y"] != UNK and r["cur"] != UNK]
    if len(rows) < 50:
        return
    cid = torch.tensor([r["creator"] for r in rows])
    last = torch.tensor(np.array([r["num"][-1] for r in rows]), dtype=torch.float32)
    hist_cur = torch.tensor([float(r["hist"][r["cur"]]) for r in rows])
    is_home = torch.tensor([float(np.argmax(r["hist"]) == r["cur"]) for r in rows])
    y = torch.tensor([float(r["y"] == r["cur"]) for r in rows])
    w = torch.tensor(training_weights(rows, halflife_days, **_bal(balance)), dtype=torch.float32)
    cb = model.creator_stay.weight.detach().view(-1).clone().requires_grad_(True)
    cb0 = cb.detach().clone()
    wn = torch.zeros(NUM_FEATURES, requires_grad=True)
    a = torch.zeros((), requires_grad=True)
    b = torch.zeros((), requires_grad=True)
    opt = torch.optim.LBFGS([cb, wn, a, b], max_iter=100, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        z = cb[cid] + last @ wn + a * torch.log(hist_cur + 1.0) + b * is_home
        loss = (F.binary_cross_entropy_with_logits(z, y, reduction="none") * w).sum() / w.sum()
        loss = loss + l2 * (wn.pow(2).sum() + a * a + b * b + 0.1 * (cb - cb0).pow(2).sum())
        loss.backward()
        return loss

    opt.step(closure)
    with torch.no_grad():
        model.creator_stay.weight.copy_(cb.detach().view(-1, 1))
        model.stay_lin.weight.copy_(wn.detach().view(1, -1))
        model.stay_hist.copy_(a.detach())
        model.stay_home.copy_(b.detach())


def _bal(balance):
    return {} if balance is None else {"balance": balance}


def warm_start_move(model, rows, num_creators, halflife_days, lam=MOVE_L2, balance=None):
    """Fit the move part as a conditional logit over countries other than the
    current one, on the training moves: shared weights on phi, each creator's
    own weights shrunk toward them (lam), and a scale on the popularity prior.
    The trunk terms are left at their (near-zero) start. Early stopping keeps
    the full model to a few epochs, too few to learn these from scratch: in a
    Dec 2026 test the untouched move weights ranked destinations no better
    than fixed ones."""
    rows = [r for r in rows if r["y"] != UNK and r["cur"] != UNK and r["y"] != r["cur"]]
    if len(rows) < 100:
        return
    T = to_tensors(rows)
    with torch.no_grad():
        phi, _, _, is_cur = model.move_inputs(T["locs"], T["hist"], T["cand"])
        invalid = is_cur | (model.arange_c == UNK).unsqueeze(0)
        pop = model.pop.detach().clone()
    y, cid = T["y"], T["creator"]
    w = torch.tensor(training_weights(rows, halflife_days, **_bal(balance)), dtype=torch.float32)
    coef = model.coef.detach().clone().requires_grad_(True)
    dev = torch.zeros(num_creators, N_PHI, requires_grad=True)
    ps = torch.ones((), requires_grad=True)
    opt = torch.optim.LBFGS([coef, dev, ps], max_iter=200, line_search_fn="strong_wolfe")
    n = float(len(rows))

    def closure():
        opt.zero_grad()
        W = coef + dev[cid]                                            # (N, K)
        logits = torch.einsum("nck,nk->nc", phi, W) + ps * pop
        logits = logits.masked_fill(invalid, -1.0e4)
        nll = F.cross_entropy(logits, y, reduction="none")
        loss = ((nll * w).sum() + lam * dev.pow(2).sum() + 1e-3 * coef.pow(2).sum()) / n
        loss.backward()
        return loss

    opt.step(closure)
    with torch.no_grad():
        model.coef.copy_(coef.detach())
        model.creator_coef.weight.copy_(dev.detach())
        model.pop.copy_(ps.detach() * pop)


def fit_model(train_rows, val_rows, emb, num_creators, halflife_days, max_epochs=80,
              patience=8, seed=17, quiet=False, balance=None, move_warm=True):
    """Train on train_rows, early-stop on country NLL over val_rows."""
    torch.manual_seed(seed)
    np.random.seed(seed)
    train_rows = [r for r in train_rows if r["y"] != UNK]
    val_rows = [r for r in val_rows if r["y"] != UNK]
    model = UnifiedCreatorPredictor(num_creators, pop_init_from(train_rows),
                                    creator_stay_logits_from(train_rows, num_creators))
    warm_start_stay(model, train_rows, num_creators, halflife_days, balance=balance)
    if move_warm:
        warm_start_move(model, train_rows, num_creators, halflife_days, balance=balance)
    # The handful of head scalars learn fast; the trunk learns slowly and with
    # weight decay, because with ~6k windows it is what overfits first.
    head = {"coef", "pop", "creator_stay.weight", "stay_lin.weight", "stay_hist",
            "stay_home", "stay_head.bias", "creator_coef.weight"}
    g_head, g_decay, g_plain = [], [], []
    for name, p in model.named_parameters():
        if name in head:
            g_head.append(p)
        elif name.endswith("bias") or "norm" in name:
            g_plain.append(p)
        else:
            g_decay.append(p)
    opt = torch.optim.AdamW([{"params": g_head, "lr": 2e-3, "weight_decay": 0.0},
                             {"params": g_decay, "lr": 5e-4, "weight_decay": 0.05},
                             {"params": g_plain, "lr": 5e-4, "weight_decay": 0.0}])
    region_onehot = torch.from_numpy(REGION_ONEHOT)
    T = to_tensors(train_rows)
    V = to_tensors(val_rows) if val_rows else None
    w = torch.tensor(training_weights(train_rows, halflife_days, **_bal(balance)), dtype=torch.float32)
    # Early stopping scores the validation windows with the same weighting
    # as training.
    wv = (torch.tensor(training_weights(val_rows, halflife_days, **_bal(balance)), dtype=torch.float32)
          if val_rows else None)
    region_y = torch.from_numpy(np.array([int(np.argmax(REGION_ONEHOT[r["y"]]))
                                          for r in train_rows]))
    huber = nn.SmoothL1Loss(reduction="none")
    n, batch = len(train_rows), 64
    best_state, best_nll, best_epoch, bad = None, float("inf"), max_epochs, 0
    if V is not None:
        # The warm start is a candidate too: training only replaces it if it
        # does better on the validation windows.
        model.eval()
        with torch.no_grad():
            lp = _forward(model, V, torch.arange(len(val_rows)), emb)[0]
            best_nll = float((-lp.gather(1, V["y"].unsqueeze(1)).squeeze(1) * wv).sum() / wv.sum())
        best_state, best_epoch = {k: v.clone() for k, v in model.state_dict().items()}, 0

    for epoch in range(max_epochs):
        model.train()
        perm = torch.randperm(n)
        for i in range(0, n, batch):
            sel = perm[i:i + batch]
            log_probs, pred_gap = _forward(model, T, sel, emb)
            nll = -log_probs.gather(1, T["y"][sel].unsqueeze(1)).squeeze(1)
            region_lp = torch.log((log_probs.exp() @ region_onehot).clamp(min=1e-9))
            region_nll = -region_lp.gather(1, region_y[sel].unsqueeze(1)).squeeze(1)
            loss_vec = nll + 0.3 * region_nll + 0.5 * huber(pred_gap, T["y_gap"][sel])
            ws = w[sel]
            loss = (loss_vec * ws).sum() / ws.sum().clamp(min=1e-6)
            if torch.isfinite(loss):
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()

        if V is not None:
            model.eval()
            with torch.no_grad():
                lp = _forward(model, V, torch.arange(len(val_rows)), emb)[0]
                val_nll = float((-lp.gather(1, V["y"].unsqueeze(1)).squeeze(1) * wv).sum() / wv.sum())
            if val_nll < best_nll - 1e-4:
                best_nll, best_epoch, bad = val_nll, epoch + 1, 0
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                bad += 1
                if bad >= patience and epoch >= 5:
                    if not quiet:
                        print(f"    early stop at epoch {epoch + 1} (best {best_epoch}, "
                              f"val nll {best_nll:.3f})")
                    break
    if best_state:
        model.load_state_dict(best_state)
    return model, best_epoch


# ---------------------------------------------------------------------------
# Checkpoints and fine-tuning
# ---------------------------------------------------------------------------
CONFIG = {"d_model": 64, "n_heads": 4, "n_layers": 2, "sem_dim": 384}


def save_checkpoint(model, path, creators, meta):
    """Weights plus everything that must match for them to be reused."""
    torch.save({"state_dict": model.state_dict(), "creators": list(creators),
                "vocab": list(VOCAB), "num_features": NUM_FEATURES, "context": CONTEXT,
                "config": dict(CONFIG), "meta": dict(meta)}, str(path))


def load_checkpoint(path, creators):
    """(model, None) if the checkpoint at `path` fits this run, else (None, reason)."""
    import os
    if not os.path.exists(path):
        return None, "no published checkpoint"
    ck = torch.load(str(path), map_location="cpu", weights_only=True)
    if ck.get("vocab") != list(VOCAB):
        return None, "country vocabulary changed"
    if ck.get("creators") != list(creators):
        return None, (f"creator list changed ({len(ck.get('creators', []))} in checkpoint, "
                      f"{len(creators)} now)")
    if ck.get("num_features") != NUM_FEATURES or ck.get("context") != CONTEXT:
        return None, "feature layout changed"
    if ck.get("config") != CONFIG:
        return None, "architecture changed"
    model = UnifiedCreatorPredictor(len(creators), np.zeros(C, np.float32),
                                    np.zeros(len(creators), np.float32))
    try:
        model.load_state_dict(ck["state_dict"])
    except RuntimeError as exc:
        return None, f"weights do not fit: {exc}"
    return model, None


def nll_on(model, rows, emb):
    rows = [r for r in rows if r["y"] != UNK]
    if not rows:
        return float("nan")
    P, _ = predict(model, rows, emb)
    y = np.array([r["y"] for r in rows])
    return float(-np.log(np.clip(P[np.arange(len(y)), y], 1e-9, 1)).mean())


def finetune_model(model, rows, emb, recent_days=365, halflife_days=90, epochs=3, seed=17):
    """Continue training the published model on the latest windows.

    Only windows from the last `recent_days`, weighted toward the newest
    (half-life `halflife_days`), a few epochs at reduced learning rates: enough
    to take in new uploads without re-deriving everything the weekly full
    retrain established, which also resets any drift.
    """
    torch.manual_seed(seed)
    rows = [r for r in rows if r["y"] != UNK]
    newest = max(r["date"] for r in rows)
    ft = [r for r in rows if (newest - r["date"]).days <= recent_days]
    head = {"coef", "pop", "creator_stay.weight", "stay_lin.weight", "stay_hist",
            "stay_home", "stay_head.bias", "creator_coef.weight"}
    g_head, g_decay, g_plain = [], [], []
    for name, p in model.named_parameters():
        (g_head if name in head else g_plain if (name.endswith("bias") or "norm" in name)
         else g_decay).append(p)
    opt = torch.optim.AdamW([{"params": g_head, "lr": 1e-3, "weight_decay": 0.0},
                             {"params": g_decay, "lr": 2e-4, "weight_decay": 0.05},
                             {"params": g_plain, "lr": 2e-4, "weight_decay": 0.0}])
    region_onehot = torch.from_numpy(REGION_ONEHOT)
    T = to_tensors(ft)
    w = torch.tensor(training_weights(ft, halflife_days), dtype=torch.float32)
    region_y = torch.from_numpy(np.array([int(np.argmax(REGION_ONEHOT[r["y"]])) for r in ft]))
    huber = nn.SmoothL1Loss(reduction="none")
    for _ in range(epochs):
        model.train()
        perm = torch.randperm(len(ft))
        for i in range(0, len(ft), 64):
            sel = perm[i:i + 64]
            log_probs, pred_gap = _forward(model, T, sel, emb)
            nll = -log_probs.gather(1, T["y"][sel].unsqueeze(1)).squeeze(1)
            region_lp = torch.log((log_probs.exp() @ region_onehot).clamp(min=1e-9))
            region_nll = -region_lp.gather(1, region_y[sel].unsqueeze(1)).squeeze(1)
            loss_vec = nll + 0.3 * region_nll + 0.5 * huber(pred_gap, T["y_gap"][sel])
            ws = w[sel]
            loss = (loss_vec * ws).sum() / ws.sum().clamp(min=1e-6)
            if torch.isfinite(loss):
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
    model.eval()
    return model, len(ft)


def export_onnx(model, path):
    model.eval()
    dummy = (torch.zeros(1, dtype=torch.long), torch.zeros(1, CONTEXT, dtype=torch.long),
             torch.zeros(1, CONTEXT, 384), torch.zeros(1, CONTEXT, NUM_FEATURES),
             torch.zeros(1, C), torch.zeros(1, C, N_CAND))
    kwargs = dict(input_names=["creator_ids", "loc_ids", "semantics", "num_feats", "hist_counts",
                               "cand_feats"],
                  output_names=["loc_logits", "pred_log_gap"], opset_version=17)
    try:
        torch.onnx.export(model, dummy, str(path), dynamo=False, **kwargs)
    except TypeError:
        torch.onnx.export(model, dummy, str(path), **kwargs)


def check_onnx_parity(model, path, rows, emb):
    """Run the exported graph on real forecast inputs and compare with torch.
    Returns the max absolute difference in probability."""
    import onnxruntime as ort
    sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    T = to_tensors(rows)
    worst = 0.0
    model.eval()
    for i in range(len(rows)):
        sel = torch.tensor([i])
        with torch.no_grad():
            lp, g = _forward(model, T, sel, emb)
        out = sess.run(None, {
            "creator_ids": T["creator"][sel].numpy(), "loc_ids": T["locs"][sel].numpy(),
            "semantics": emb[T["sem_idx"][sel]].numpy(), "num_feats": T["num"][sel].numpy(),
            "hist_counts": T["hist"][sel].numpy(), "cand_feats": T["cand"][sel].numpy()})
        worst = max(worst, float(np.abs(np.exp(out[0]) - lp.exp().numpy()).max()),
                    float(abs(out[1][0] - g.numpy()[0])))
    return worst


__all__ = ["UnifiedCreatorPredictor", "fit_model", "finetune_model", "predict",
           "export_onnx", "check_onnx_parity", "save_checkpoint", "load_checkpoint",
           "nll_on", "REGIONS"]
