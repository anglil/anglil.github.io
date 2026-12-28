"""
Unified next-upload predictor for a set of travel channels: which COUNTRY the
next video covers, and when it is published.

One shared model, not one per creator: creator identity is an embedding.
Every upload is labelled with an ISO 3166-1 country by creator_geo (uploader
coordinates, location description, flags and place names in title, tags and
description); the model predicts a distribution over all countries, and
regions are only roll-ups of those probabilities for display.

Held-out protocol: rolling-origin. All windows are ordered by publication
date; each of N_FOLDS folds trains on everything before its origin and tests
on the block right after, which is what the weekly retrain actually faces.
Two baselines are scored on the same blocks: persistence (next = current
country) and a frequency model (creator's stay rate; otherwise countries in
proportion to the creator's past visits plus corpus popularity).

Run:  YOUTUBE_API_KEY=... python scripts/train_and_export.py
      CORPUS_PATH=corpus.json.gz DRY_RUN=1 python scripts/train_and_export.py
        (offline: data path, labels and baselines only; no torch needed)
"""
import gzip
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import creator_geo as G  # noqa: E402
import creator_features as CF  # noqa: E402
from creator_data import (CREATORS, DISPLAY_CREATORS, MIN_VIDEOS,  # noqa: E402
                          fetch_raw_videos, require_api_key, resolve_channel_id)

OUT_DIR = Path(os.environ.get("OUT_DIR", "creator-predictor"))
SEED = 17
HALFLIFE_DAYS = 365.0
N_FOLDS = 4
DRY_RUN = os.environ.get("DRY_RUN") == "1"
TOP_K_COUNTRIES = 8


def load_corpus():
    """{creator: [raw record]} from the API, or from a dump when CORPUS_PATH is set."""
    path = os.environ.get("CORPUS_PATH")
    if path:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            dump = json.load(f)
        print(f"corpus from {path} (dumped {dump['dumped_utc']})")
        return {n: d["videos"] for n, d in dump["creators"].items()}
    api_key = require_api_key()
    coverage, out = Counter(), {}
    for name, spec in CREATORS.items():
        try:
            cid = resolve_channel_id(spec, api_key)
            out[name] = fetch_raw_videos(cid, api_key, coverage)
            print(f"[{name}] {cid}: {len(out[name])} long-form uploads", flush=True)
        except SystemExit as exc:
            print(f"[{name}] SKIPPED: {exc}", flush=True)
    total = coverage.pop("_total", 0) or 1
    print("  field coverage: " + ", ".join(
        f"{k} {v / total:.1%}" for k, v in sorted(coverage.items(), key=lambda kv: -kv[1])))
    return out


def embed_all(per_creator, creator_names):
    """Global embedding table: row 0 is padding, then every upload in creator
    order. Returns (table, {creator: offset of its first upload})."""
    texts, offsets = [], {}
    for name in creator_names:
        offsets[name] = 1 + len(texts)
        texts.extend(CF.embed_text(v) for v in per_creator[name])
    if DRY_RUN:
        rng = np.random.default_rng(SEED)
        table = rng.normal(size=(len(texts) + 1, 384)).astype(np.float32) * 0.05
    else:
        from sentence_transformers import SentenceTransformer
        embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
        table = embedder.encode(texts, normalize_embeddings=True, batch_size=64,
                                show_progress_bar=False).astype(np.float32)
        table = np.concatenate([np.zeros((1, table.shape[1]), np.float32), table])
    table[0] = 0.0
    return table, offsets


def date_split(rows, frac):
    ordered = sorted(rows, key=lambda r: r["date"])
    cut = max(1, int(len(ordered) * frac))
    return ordered[:cut], ordered[cut:]


def mean_metrics(folds, keys):
    out = {}
    for k in keys:
        vals = [m[k] for m in folds if k in m]
        out[k] = round(float(np.mean(vals)), 4) if vals else None
    return out


def country_card(iso3):
    c = G.COUNTRIES[iso3]
    return {"iso3": iso3, "name": c["name"], "flag": c["flag"],
            "region": G.region_of(iso3)}


def main():
    np.random.seed(SEED)
    raw = load_corpus()

    # ---- labels ----------------------------------------------------------
    summary = G.label_corpus(raw)
    print(f"\nlabels: {dict(summary)}")
    creator_names, per_creator = [], {}
    for name, vids in raw.items():
        if len(vids) < MIN_VIDEOS:
            print(f"[{name}] SKIPPED: only {len(vids)} long-form uploads")
            continue
        creator_names.append(name)
        per_creator[name] = CF.prepare(vids)
        src = Counter(v["label_source"] for v in vids)
        unk = sum(v["country"] == "UNK" for v in vids)
        print(f"  {name:18} {len(vids):4d} uploads  UNK {unk / len(vids):5.1%}  "
              f"countries {len({v['country'] for v in vids} - {'UNK'}):3d}  "
              f"sources {dict(src.most_common(4))}")
    # Recent uploads on the displayed channels that no evidence places: the
    # ones to read and add to label_overrides.json.
    cutoff = datetime.now(timezone.utc) - timedelta(days=365)
    todo = [(n, v) for n in creator_names if n in DISPLAY_CREATORS for v in per_creator[n]
            if v["country"] == "UNK" and v["ts"] >= cutoff]
    if todo:
        print(f"  unplaced uploads on displayed channels, last 12 months ({len(todo)}):")
        for n, v in todo:
            print(f"    {n:18} {v['date']} {v['video_id']}  {v['title'][:60]}")
    seen = Counter(v["country"] for n in creator_names for v in per_creator[n]
                   if v["country"] != "UNK")
    print(f"  {sum(seen.values())} labelled uploads across {len(seen)} countries "
          f"({sum(1 for x in seen.values() if x >= 20)} with 20+); "
          f"vocabulary {CF.C - 1} countries + UNK")

    # ---- rows -------------------------------------------------------------
    emb_table, offsets = embed_all(per_creator, creator_names)
    all_rows, last_rows, forecast_rows = [], [], {}
    for c_idx, name in enumerate(creator_names):
        rows = CF.build_rows(per_creator[name], c_idx, offsets[name])
        all_rows.extend(rows)
        last_rows.append(rows[-1])
        forecast_rows[name] = CF.forecast_row(per_creator[name], c_idx, offsets[name])
    all_rows.sort(key=lambda r: r["date"])
    print(f"\nwindows: {len(all_rows)} across {len(creator_names)} creators")

    if not DRY_RUN:
        import torch
        from creator_model import check_onnx_parity, export_onnx, fit_model, predict
        torch.manual_seed(SEED)
        emb = torch.from_numpy(emb_table)

    # ---- rolling-origin evaluation ---------------------------------------
    n = len(all_rows)
    origins = [int(n * (0.60 + 0.10 * k)) for k in range(N_FOLDS)] + [n]
    fold_model, fold_freq, fold_epochs = [], [], []
    print(f"\nrolling-origin evaluation ({N_FOLDS} folds, recency-weighted):")
    for k in range(N_FOLDS):
        tr_rows, te_rows = all_rows[:origins[k]], all_rows[origins[k]:origins[k + 1]]
        span = f"{te_rows[0]['date']:%Y-%m}..{te_rows[-1]['date']:%Y-%m}"
        fold_freq.append(CF.score(CF.frequency_baseline(tr_rows, te_rows, len(creator_names)),
                                  te_rows, f"fold {k + 1} {span} frequency baseline"))
        if not DRY_RUN:
            inner_tr, inner_val = date_split(tr_rows, 0.90)
            model, best_ep = fit_model(inner_tr, inner_val, emb, len(creator_names),
                                       HALFLIFE_DAYS, quiet=True, seed=SEED)
            fold_epochs.append(best_ep)
            P, pg = predict(model, te_rows, emb)
            m = CF.score(P, te_rows, f"fold {k + 1} {span} model (ep {best_ep})")
            gaps = np.array([r["raw_gap"] for r in te_rows])
            m["gap_mae_days"] = round(float(np.abs(pg - gaps).mean()), 2)
            fold_model.append(m)

    keys = ("top1", "top3", "top5", "nll", "persistence_top1", "move_top5", "move_rate",
            "region_top1", "region_top3", "stay_auc", "top1_km_mean", "expected_km_mean",
            "gap_mae_days")
    freq_mean = mean_metrics(fold_freq, keys)
    model_mean = mean_metrics(fold_model, keys) if fold_model else {}
    print(f"\n  MEAN frequency baseline: {freq_mean}")
    if model_mean:
        print(f"  MEAN model:              {model_mean}")
        print("  model - baseline: " + ", ".join(
            f"{k} {model_mean[k] - freq_mean[k]:+.4f}" for k in
            ("top1", "top3", "top5", "nll", "move_top5", "region_top1", "stay_auc")
            if model_mean.get(k) is not None and freq_mean.get(k) is not None))

    if DRY_RUN:
        print("\nDRY_RUN: stopping before training/export.")
        return

    # ---- final model on everything, for serving ---------------------------
    final_tr, final_val = date_split(all_rows, 0.90)
    epochs = int(np.median(fold_epochs)) if fold_epochs else 30
    print(f"\nfinal fit on all {len(all_rows)} windows (median fold best epoch {epochs}):")
    model, _ = fit_model(final_tr, final_val, emb, len(creator_names), HALFLIFE_DAYS,
                         max_epochs=max(15, epochs + 10), seed=SEED)
    P_last, _ = predict(model, last_rows, emb)
    P_train, _ = predict(model, final_tr, emb)
    metrics = {
        "granularity": "country",
        "rolling_origin_mean": model_mean,
        "rolling_origin_folds": fold_model,
        "baseline_frequency_mean": freq_mean,
        "baseline_frequency_folds": fold_freq,
        "last_video_per_channel": CF.score(P_last, last_rows, "last video/channel"),
        "train_fit": CF.score(P_train, final_tr, "train (fit check)"),
        "halflife_days": HALFLIFE_DAYS,
        "n_creators": len(creator_names),
        "n_windows": len(all_rows),
        "n_labelled_uploads": int(sum(seen.values())),
        "n_countries_seen": len(seen),
        "label_sources": {k: int(v) for k, v in summary.items()},
    }

    # ---- forecasts ----------------------------------------------------------
    print("\nforecast: next upload for each creator")
    names = list(forecast_rows)
    P_fc, gap_fc = predict(model, [forecast_rows[nm] for nm in names], emb)
    forecasts = {}
    for i, name in enumerate(names):
        p = P_fc[i].copy()
        p[CF.UNK] = 0.0
        p /= p.sum()
        last = per_creator[name][-1]
        cur = forecast_rows[name]["cur"]
        cur_iso = CF.VOCAB[cur] if cur != CF.UNK else None
        order = [j for j in np.argsort(-p) if j != CF.UNK][:TOP_K_COUNTRIES]
        region_p = p @ CF.REGION_ONEHOT
        r_order = np.argsort(-region_p)[:3]
        days = float(max(1.0, gap_fc[i]))
        eta = last["ts"] + timedelta(days=days)
        forecasts[name] = {
            "last_video": last["title"][:90],
            "last_published": last["date"],
            "current_country": country_card(cur_iso) if cur_iso else None,
            "p_stay": round(float(p[cur]), 4) if cur_iso else None,
            "top_countries": [{**country_card(CF.VOCAB[j]), "prob": round(float(p[j]), 4)}
                              for j in order],
            "top_regions": [{"region": CF.REGIONS[r], "name": G.REGION_NAMES[CF.REGIONS[r]],
                             "prob": round(float(region_p[r]), 4)} for r in r_order],
            "days_until_next": round(days, 1),
            "expected_next_upload": eta.strftime("%Y-%m-%d"),
        }
        shown = "  ".join(f"{c['name']} {c['prob']:.0%}" for c in forecasts[name]["top_countries"][:4])
        print(f"  {name:18} now={cur_iso or '?':4} P(stay)={forecasts[name]['p_stay']}  "
              f"next: {shown}  in ~{days:.0f}d ({eta:%Y-%m-%d})")

    # ---- export --------------------------------------------------------------
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    onnx_path = OUT_DIR / "travel_predictor.onnx"
    export_onnx(model, onnx_path)
    worst = check_onnx_parity(model, onnx_path, [forecast_rows[nm] for nm in names], emb)
    print(f"\nONNX vs torch on the forecast inputs: max |diff| = {worst:.2e}")
    if worst > 1e-3:
        raise SystemExit("ONNX export disagrees with the torch model; not publishing.")
    metrics["onnx_parity_max_abs_diff"] = float(f"{worst:.2e}")

    display = [c for c in DISPLAY_CREATORS if c in creator_names]
    recent = {}
    for name in display:
        vids = per_creator[name]
        fr = forecast_rows[name]
        start = max(0, len(vids) - CF.CONTEXT)
        recent[name] = {
            "videos": [{"title": v["title"], "date": v["date"], "country": v["country"],
                        "label_source": v["label_source"], "embed_text": CF.embed_text(v)}
                       for v in vids[start:]],
            # Per-upload numeric features, aligned with `videos`. Precomputed
            # here so the page cannot build them differently.
            "num_feats": [[round(x, 6) for x in row]
                          for row in CF.step_features(vids)[start:]],
            "hist_counts": {CF.VOCAB[j]: int(fr["hist"][j]) for j in np.nonzero(fr["hist"])[0]},
        }

    country_info = {c: {"name": G.COUNTRIES[c]["name"], "flag": G.COUNTRIES[c]["flag"],
                        "a2": G.COUNTRIES[c]["a2"], "num": G.COUNTRIES[c]["num"],
                        "region": G.region_of(c),
                        "lat": G.COUNTRIES[c]["lat"], "lon": G.COUNTRIES[c]["lon"]}
                    for c in CF.VOCAB[1:]}
    with open(OUT_DIR / "metadata.json", "w", encoding="utf-8") as f:
        json.dump({
            "creators": creator_names,
            "display_creators": display,
            "countries": CF.VOCAB,
            "country_info": country_info,
            "regions": CF.REGIONS,
            "region_names": {r: G.REGION_NAMES[r] for r in CF.REGIONS},
            "window_size": CF.CONTEXT,
            "num_features": CF.NUM_FEATURES,
            "metrics": metrics,
            "last_trained_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }, f, indent=1, ensure_ascii=False)
    with open(OUT_DIR / "recent_sequences.json", "w", encoding="utf-8") as f:
        json.dump(recent, f, indent=1, ensure_ascii=False)
    with open(OUT_DIR / "forecasts.json", "w", encoding="utf-8") as f:
        json.dump(forecasts, f, indent=2, ensure_ascii=False)
    print(f"\nwrote {OUT_DIR}/{{travel_predictor.onnx,metadata.json,recent_sequences.json,forecasts.json}}")


if __name__ == "__main__":
    main()
