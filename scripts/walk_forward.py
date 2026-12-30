"""
Walk-forward test of the creator predictor's country forecast on every
labelled upload.

For each calendar month from WF_START, the destination model (creator_dest.py)
is fitted on the uploads of every channel published before that month, then
forecasts each upload published in that month from the inputs it had right
after the channel's previous upload. No upload is ever predicted by a model
that has seen it, or anything after it. The frequency baseline gets the same
treatment (the channel's stay rate, then its visit counts plus corpus
popularity). The stay calibration (creator_stay.py) is fitted on earlier
months' walk-forward predictions only, at the moment of the previous upload
(no elapsed-time update).

(The Dec 30 2026 run of this test on the transformer that preceded the
destination model is in the creator_walkforward workflow's history:
moved-to country in the top 5 for 35.6% of 2,617 moves since 2018.)

Output (stdout): one "WF|{json}" line per predicted upload, then summaries per
channel and per year. WF_SCOPE=data instead prints one "UP|{json}" line per
upload (channel, date, country label, countries its text names, gap) for
offline experiments, and stops before any fitting. WF_SEM=0 leaves out the
pretrained country representations; WF_TEXT=1 adds the upload-text inputs
(each upload's words compared with every country's vector; embeddings cached
in DEST_EMB_CACHE).

Run from the repository root; nothing is published.
"""
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import creator_dest as CD  # noqa: E402
import creator_features as CF  # noqa: E402
import creator_geo as G  # noqa: E402
import creator_stay as CS  # noqa: E402
import train_and_export as TE  # noqa: E402
from creator_data import DISPLAY_CREATORS, MIN_VIDEOS  # noqa: E402

SCOPE = os.environ.get("WF_SCOPE", "full").strip() or "full"
START = os.environ.get("WF_START", "2018-01").strip() or "2018-01"
USE_SEM = os.environ.get("WF_SEM", "1").strip() != "0"
USE_TEXT = os.environ.get("WF_TEXT", "0").strip() == "1"
MIN_TRAIN = 800              # uploads with a known previous country before the first fit
MIN_CAL = 300                # earlier walk-forward predictions before calibrating


def month_starts(first, last):
    y, m = first.year, first.month
    out = []
    while (y, m) <= (last.year, last.month):
        out.append(datetime(y, m, 1, tzinfo=timezone.utc))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out.append(datetime(y, m, 1, tzinfo=timezone.utc))
    return out


def ranks(P, rows):
    """Per row: rank of the true country (0 = top), its probability, the top 5,
    and the rank among countries other than the current one (moves only)."""
    P = np.asarray(P, float).copy()
    P[:, CF.UNK] = 0.0
    P /= P.sum(1, keepdims=True)
    out = []
    for i, r in enumerate(rows):
        order = np.argsort(-P[i])
        order = order[order != CF.UNK]
        pos = {j: k for k, j in enumerate(order)}
        y, cur = r["y"], r["cur"]
        moved = cur != CF.UNK and y != cur
        mrank = None
        if moved:
            mv = order[order != cur]
            mrank = int(np.nonzero(mv == y)[0][0])
        out.append({"r": pos[y], "p": float(P[i, y]), "t5": [CF.VOCAB[j] for j in order[:5]],
                    "mr": mrank, "top": int(order[0])})
    return out


def stats(rows, key="m"):
    if not rows:
        return {"n": 0}
    rk = np.array([x[key]["r"] for x in rows])
    pp = np.array([max(1e-9, x[key]["p"]) for x in rows])
    mv = [x[key]["mr"] for x in rows if x["mv"]]
    return {"n": len(rows), "top1": round(float((rk == 0).mean()), 4),
            "top3": round(float((rk < 3).mean()), 4), "top5": round(float((rk < 5).mean()), 4),
            "nll": round(float(-np.log(pp).mean()), 4), "moves": len(mv),
            "move_top1": round(float(np.mean([m == 0 for m in mv])), 4) if mv else None,
            "move_top5": round(float(np.mean([m < 5 for m in mv])), 4) if mv else None}


def main():
    raw, _ = TE.load_corpus()
    summary = G.label_corpus(raw)
    print(f"labels: {dict(summary)}")
    names, per = [], {}
    for name, vids in raw.items():
        if len(vids) < MIN_VIDEOS:
            continue
        names.append(name)
        per[name] = CF.prepare(vids)

    if SCOPE == "data":
        for name in names:
            for v in per[name]:
                print("UP|" + json.dumps({
                    "c": name, "id": v["video_id"], "t": v["published"], "y": v["country"],
                    "src": v["label_source"], "n": [CF.VOCAB[j] for j in v.get("named", [])],
                    "g": v["gap_days"], "dur": v.get("duration_min"),
                    "geo": 1 if v.get("geo") else 0, "title": (v.get("title") or "")[:90],
                    **({"short": 1} if v.get("short") else {})},
                    ensure_ascii=False))
        print("data scope: done")
        return

    rows = []
    for c_idx, name in enumerate(names):
        rows.extend(CF.build_rows(per[name], c_idx, 0))
    rows.sort(key=lambda r: r["date"])
    sem = CD.load_semantics() if USE_SEM else None
    text_emb = (CD.embed_texts(per, names, os.environ.get("DEST_EMB_CACHE", ""))
                if USE_TEXT and sem is not None else None)
    corpus = CD.from_per_creator(per, names, sem=sem, borders=CD.load_borders() if USE_SEM else None,
                                 text_emb=text_emb)
    print(f"windows: {len(rows)} across {len(names)} channels; {len(corpus.y)} uploads with a known "
          f"previous country; country representations {'on' if sem is not None else 'off'}; "
          f"upload-text inputs {'on' if corpus.text is not None else 'off'}")

    start = datetime.fromisoformat(START + "-01").replace(tzinfo=timezone.utc)
    months = month_starts(max(start, rows[0]["date"]), rows[-1]["date"])
    records, past_stay, init = [], [], None
    for m0, m1 in zip(months, months[1:]):
        tr_ev = np.nonzero(corpus.t < m0.timestamp())[0]
        tr = [r for r in rows if r["date"] < m0]
        te = [r for r in rows if m0 <= r["date"] < m1 and r["y"] != CF.UNK]
        if len(tr_ev) < MIN_TRAIN or not te:
            continue
        dm = CD.Model(corpus, use_sem=USE_SEM).fit(tr_ev, m0.timestamp(), init=init)
        init = dm.choice
        F = CF.frequency_baseline(tr, te, len(names))
        P = TE.dest_rows(dm, corpus, te, F)
        # Stay calibration fitted on earlier months' walk-forward predictions only.
        Pc = P.copy()
        d = CS.collect(P, np.zeros(len(te)), te)
        if sum(len(x["p"]) for x in past_stay) >= MIN_CAL:
            cal = CS.fit(CS._concat(past_stay), names, recal=True)
            p_new = np.array([CS.apply(p, names[c], cal) for p, c in zip(d["p"], d["c"])])
            sel = list(d["idx"])
            if sel:
                Pc[sel] = CS.adjust_probs(P[sel], [te[i] for i in sel], p_new)
        past_stay.append(d)
        rm, rc, rf = ranks(P, te), ranks(Pc, te), ranks(F, te)
        for i, r in enumerate(te):
            cur = r["cur"]
            rec = {"c": names[r["creator"]], "d": r["date"].strftime("%Y-%m-%d"), "vid": r.get("vid"),
                   "y": CF.VOCAB[r["y"]], "cur": CF.VOCAB[cur] if cur != CF.UNK else None,
                   "mv": bool(cur != CF.UNK and r["y"] != cur),
                   "named": [CF.VOCAB[j] for j in r.get("named1", [])],
                   "m": rm[i], "mc": rc[i], "f": rf[i],
                   "km": round(float(CF.DIST_KM[rm[i]["top"], r["y"]])), "ntr": len(tr_ev)}
            for k in ("m", "mc", "f"):
                rec[k] = {kk: vv for kk, vv in rec[k].items() if kk != "top"}
            records.append(rec)
            print("WF|" + json.dumps(rec, ensure_ascii=False))
        mstats = stats([x for x in records if x["d"] >= m0.strftime("%Y-%m-%d")], "mc")
        print(f"month {m0:%Y-%m}: fitted on {len(tr_ev)} uploads, predicted {len(te)}: {mstats}", flush=True)

    # ---- summaries ---------------------------------------------------------
    def table(title, groups):
        print(f"\n{title}")
        print(f"  {'':22}{'n':>6}{'moves':>7} | {'model top1':>10}{'top5':>7}{'move5':>7}{'nll':>7}"
              f" | {'calib nll':>9} | {'freq top1':>9}{'top5':>7}{'move5':>7}{'nll':>7} | {'stay top1':>9}")
        for g, xs in groups:
            if not xs:          # e.g. a channel with no uploads since 2023
                continue
            m, c, f = stats(xs, "m"), stats(xs, "mc"), stats(xs, "f")
            stay = np.mean([not x["mv"] for x in xs if x["cur"]]) if xs else 0
            print(f"  {g:22}{m['n']:>6}{m['moves']:>7} | {m['top1']:>10.1%}{m['top5']:>7.1%}"
                  f"{(m['move_top5'] or 0):>7.1%}{m['nll']:>7.2f} | {c['nll']:>9.2f} | {f['top1']:>9.1%}"
                  f"{f['top5']:>7.1%}{(f['move_top5'] or 0):>7.1%}{f['nll']:>7.2f} | {stay:>9.1%}")

    by_c = defaultdict(list)
    by_y = defaultdict(list)
    for x in records:
        by_c[x["c"]].append(x)
        by_y[x["d"][:4]].append(x)
    shown = [c for c in DISPLAY_CREATORS if c in by_c]
    table("all channels", [("all", records)] + sorted(by_y.items()))
    table("per channel, every predicted upload", [(c, by_c[c]) for c in shown] +
          [(c, by_c[c]) for c in sorted(by_c) if c not in shown])
    table("per channel, since 2023", [(c, [x for x in by_c[c] if x["d"] >= "2023"]) for c in shown] +
          [(c, [x for x in by_c[c] if x["d"] >= "2023"]) for c in sorted(by_c) if c not in shown])
    six = [x for x in records if x["c"] in shown]
    table("the six shown channels, per year",
          sorted((y, [x for x in six if x["d"][:4] == y]) for y in {x["d"][:4] for x in six}))


if __name__ == "__main__":
    main()
