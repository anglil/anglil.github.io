"""
Forward check: score forecasts on uploads that did not exist when they were made.

The held-out folds score the model on past uploads using their text as YouTube
returns it today, and creators sometimes edit a description after the next
video is out ("next episode: ..."). This check cannot see such edits:

* Every published forecast is logged (top 20 countries, the rest's total mass,
  the stay odds), with the upload it was made after.
* When a channel's next upload appears, the latest forecast made after the
  previous upload and before this one was published is scored.
* Each upload's text is saved the first time a run sees it (if within
  SNAPSHOT_DAYS of publication), so features can later be rebuilt from the
  text as it was then rather than as edited since.

Both files ride along on the model branch from run to run.
"""
import gzip
import json
import math
from datetime import datetime, timedelta, timezone

LOG_FILE = "forecast_log.json.gz"
SNAP_FILE = "text_snapshots.json.gz"
TOP_K = 20
SNAPSHOT_DAYS = 3
KEEP_DAYS = 400


def _read(path, default):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, obj):
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(prev_dir):
    log = _read(prev_dir / LOG_FILE, {})
    log.setdefault("since", None)
    log.setdefault("forecasts", [])
    log.setdefault("scored", [])
    return log, _read(prev_dir / SNAP_FILE, {})


def apply_snapshots(raw, snaps):
    """Give uploads with a saved snapshot their text as first seen."""
    for vids in raw.values():
        for v in vids:
            s = snaps.get(v.get("video_id"))
            if s:
                v["text_snapshot"] = s


def add_snapshots(raw, snaps, now):
    """Save the text of uploads seen for the first time, within SNAPSHOT_DAYS of
    publication (older ones may already have been edited)."""
    added = 0
    for vids in raw.values():
        for v in vids:
            vid = v.get("video_id")
            if not vid or vid in snaps:
                continue
            pub = _parse(v["published"])
            if now - pub <= timedelta(days=SNAPSHOT_DAYS):
                snaps[vid] = {"seen": _iso(now), "published": v["published"],
                              "title": v.get("title") or "", "description": v.get("description") or "",
                              "tags": list(v.get("tags") or [])}
                added += 1
    cutoff = now - timedelta(days=KEEP_DAYS)
    for vid in [k for k, s in snaps.items() if _parse(s["published"]) < cutoff]:
        del snaps[vid]
    return added


def record(log, name, made, model_version, last, cur_iso, p_stay, probs, vocab):
    """Log one channel's forecast. probs: full distribution over vocab."""
    order = sorted(range(1, len(vocab)), key=lambda j: -probs[j])[:TOP_K]
    top = [[vocab[j], round(float(probs[j]), 6)] for j in order]
    log["forecasts"].append({
        "c": name, "made": _iso(made), "mv": model_version,
        "after": last["video_id"], "after_pub": last["published"],
        "cur": cur_iso, "p_stay": None if p_stay is None else round(float(p_stay), 6),
        "top": top, "rest": round(max(0.0, 1.0 - sum(p for _, p in top)), 6)})
    if log["since"] is None:
        log["since"] = _iso(made)


def score(log, per_creator, n_countries):
    """Score each channel's uploads against the latest forecast made after the
    previous upload and before this one was published."""
    done = {(s["c"], s["next"]) for s in log["scored"]}
    by_c = {}
    for f in log["forecasts"]:
        by_c.setdefault(f["c"], []).append(f)
    new = 0
    for name, fs in by_c.items():
        vids = per_creator.get(name) or []
        idx = {v["video_id"]: i for i, v in enumerate(vids)}
        for i in range(1, len(vids)):
            nxt, prev = vids[i], vids[i - 1]
            if (name, nxt["video_id"]) in done or nxt["country"] == "UNK":
                continue
            pub = _parse(nxt["published"])
            cands = [f for f in fs if f["after"] == prev["video_id"] and _parse(f["made"]) < pub]
            if not cands or idx.get(prev["video_id"]) != i - 1:
                continue
            f = max(cands, key=lambda x: x["made"])
            ranks = {iso: r for r, (iso, _) in enumerate(f["top"])}
            probs = dict(f["top"])
            truth = nxt["country"]
            p_true = probs.get(truth, f["rest"] / max(1, n_countries - 1 - len(f["top"])))
            moved_top = [iso for iso, _ in f["top"] if iso != f["cur"]]
            log["scored"].append({
                "c": name, "next": nxt["video_id"], "next_pub": nxt["published"], "made": f["made"],
                "mv": f["mv"], "true": truth, "cur": f["cur"],
                "stayed": None if f["cur"] is None else truth == f["cur"],
                "p_stay": f["p_stay"], "p_true": round(float(p_true), 6),
                "rank": ranks.get(truth, 99),
                "move_rank": moved_top.index(truth) if truth in moved_top else 99})
            done.add((name, nxt["video_id"]))
            new += 1
    # Keep the log bounded: forecasts superseded long ago are no longer needed.
    if log["forecasts"]:
        newest = max(_parse(f["made"]) for f in log["forecasts"])
        log["forecasts"] = [f for f in log["forecasts"]
                            if newest - _parse(f["made"]) <= timedelta(days=KEEP_DAYS)]
    return new


def summary(log, shown):
    def stats(rows):
        if not rows:
            return {"n": 0}
        moves = [r for r in rows if r["stayed"] is False]
        calls = [r for r in rows if r["stayed"] is not None and r["p_stay"] is not None]
        return {
            "n": len(rows),
            "top1": round(sum(r["rank"] == 0 for r in rows) / len(rows), 4),
            "top5": round(sum(r["rank"] < 5 for r in rows) / len(rows), 4),
            "log_loss": round(sum(-math.log(max(1e-9, r["p_true"])) for r in rows) / len(rows), 4),
            "moves": len(moves),
            "move_top5": round(sum(r["move_rank"] < 5 for r in moves) / len(moves), 4) if moves else None,
            "stay_call_acc": round(sum((r["p_stay"] > 0.5) == r["stayed"] for r in calls) / len(calls), 4)
            if calls else None}
    rows = log["scored"]
    return {"since": log["since"], "all": stats(rows), "shown": stats([r for r in rows if r["c"] in shown])}


def save(out_dir, log, snaps):
    _write(out_dir / LOG_FILE, log)
    _write(out_dir / SNAP_FILE, snaps)
