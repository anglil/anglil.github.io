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
short-range bump) and same-region. Their global coefficients are warm-started
from a conditional-logit fit and adjusted per example by the trunk, so with
~200 countries and ~6k uploads the model starts from the travel structure that
actually generalises and learns corrections on top. Country embeddings are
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
from creator_features import (C, CONTEXT, NUM_FEATURES, REGION_ONEHOT, REGIONS,
                              UNK, VOCAB, recency_weights)

N_PHI = 6
# Warm start from the conditional-logit baseline fitted on the corpus.
INIT_COEF = [0.15, 0.5, 0.6, -0.2, 0.5, 0.3]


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
    def __init__(self, num_creators, pop_init, stay_prior, sem_dim=384, d_model=64,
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

        self.stay_head = nn.Linear(d_model, 1)
        nn.init.zeros_(self.stay_head.weight)
        nn.init.constant_(self.stay_head.bias, math.log(stay_prior / (1 - stay_prior)))
        self.coef = nn.Parameter(torch.tensor(INIT_COEF, dtype=torch.float32))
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

    def forward(self, creator_ids, loc_ids, semantics, num_feats, hist_counts):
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
        ], dim=-1)                                                     # (B, C, K)
        coef = self.coef + self.coef_head(h)                           # (B, K)
        move = ((phi * coef.unsqueeze(1)).sum(-1)
                + self.out_proj(h) @ E.t()
                + self.pop)
        invalid = is_cur | (self.arange_c == UNK).unsqueeze(0)
        move = move.masked_fill(invalid, -1.0e4)

        # Clamped so log-sigmoid is finite in every runtime; with no known
        # current country, staying is impossible.
        stay_logit = (self.stay_head(h) - 60.0 * (1.0 - cur_known)).clamp(-30.0, 30.0)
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
        "y": torch.tensor([r["y"] for r in rows], dtype=torch.long),
        "y_gap": torch.tensor([r["y_gap"] for r in rows], dtype=torch.float32),
    }


def _forward(model, T, sel, emb):
    return model(T["creator"][sel], T["locs"][sel], emb[T["sem_idx"][sel]],
                 T["num"][sel], T["hist"][sel])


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
    pop = 0.6 * np.log(cnt + 1.0)
    pop[UNK] = 0.0
    return (pop - pop[1:].mean()).astype(np.float32)


def stay_prior_from(rows):
    s = [r["y"] == r["cur"] for r in rows if r["y"] != UNK and r["cur"] != UNK]
    return float(np.clip((sum(s) + 7) / (len(s) + 10), 0.05, 0.95))


def fit_model(train_rows, val_rows, emb, num_creators, halflife_days, max_epochs=80,
              patience=6, seed=17, quiet=False):
    """Train on train_rows, early-stop on country NLL over val_rows."""
    torch.manual_seed(seed)
    np.random.seed(seed)
    train_rows = [r for r in train_rows if r["y"] != UNK]
    val_rows = [r for r in val_rows if r["y"] != UNK]
    model = UnifiedCreatorPredictor(num_creators, pop_init_from(train_rows),
                                    stay_prior_from(train_rows))
    no_decay = {"coef", "pop"}
    params_d = [p for n, p in model.named_parameters()
                if n not in no_decay and not n.endswith("bias") and "norm" not in n]
    params_nd = [p for n, p in model.named_parameters()
                 if n in no_decay or n.endswith("bias") or "norm" in n]
    opt = torch.optim.AdamW([{"params": params_d, "weight_decay": 0.05},
                             {"params": params_nd, "weight_decay": 0.0}], lr=1e-3)
    region_onehot = torch.from_numpy(REGION_ONEHOT)
    T = to_tensors(train_rows)
    V = to_tensors(val_rows) if val_rows else None
    w = torch.tensor(recency_weights(train_rows, halflife_days), dtype=torch.float32)
    region_y = torch.from_numpy(np.array([int(np.argmax(REGION_ONEHOT[r["y"]]))
                                          for r in train_rows]))
    huber = nn.SmoothL1Loss(reduction="none")
    n, batch = len(train_rows), 64
    best_state, best_nll, best_epoch, bad = None, float("inf"), max_epochs, 0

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
                val_nll = float(-lp.gather(1, V["y"].unsqueeze(1)).mean())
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


def export_onnx(model, path):
    model.eval()
    dummy = (torch.zeros(1, dtype=torch.long), torch.zeros(1, CONTEXT, dtype=torch.long),
             torch.zeros(1, CONTEXT, 384), torch.zeros(1, CONTEXT, NUM_FEATURES),
             torch.zeros(1, C))
    kwargs = dict(input_names=["creator_ids", "loc_ids", "semantics", "num_feats", "hist_counts"],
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
            "hist_counts": T["hist"][sel].numpy()})
        worst = max(worst, float(np.abs(np.exp(out[0]) - lp.exp().numpy()).max()),
                    float(abs(out[1][0] - g.numpy()[0])))
    return worst


__all__ = ["UnifiedCreatorPredictor", "fit_model", "predict", "export_onnx",
           "check_onnx_parity", "REGIONS"]
