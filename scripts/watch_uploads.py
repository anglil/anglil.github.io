"""
Check every channel the published model covers for long-form uploads it has
not been trained on. Run by the workflow every 30 minutes.

The state is the published model itself: metadata.json lists, per creator,
the uploads it was trained on and the channel id. Nothing else is stored, so
a failed training run simply gets retriggered on the next check.

Writes GitHub Actions outputs to stdout:
  new=true|false
  uploads=[{"creator", "video_id", "title", "published"}, ...]   (one line)
Human-readable progress goes to stderr.

Run:  YOUTUBE_API_KEY=... python scripts/watch_uploads.py metadata.json
Cost: one playlistItems call per channel (1 quota unit each), plus one
videos call when something new turns up.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from creator_data import MIN_DURATION_MIN, api_get, require_api_key

LOOKBACK_DAYS = 30       # older uploads are left to the weekly full retrain
ITEMS_PER_CHANNEL = 8


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def emit(new, uploads):
    print(f"new={'true' if new else 'false'}")
    print("uploads=" + json.dumps(uploads, ensure_ascii=False, separators=(",", ":")))


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main(meta_path):
    import isodate

    api_key = require_api_key()
    meta = {}
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
    if not meta:
        # No published model yet: the push or weekly run that creates it will
        # include everything, so there is nothing to fine-tune.
        log("no published model yet")
        emit(False, [])
        return
    trained = {c: set(ids) for c, ids in (meta.get("trained_video_ids") or {}).items()}
    channels = meta.get("channel_ids") or {}
    if not trained or not channels:
        log("published model has no record of what it was trained on: requesting a run")
        emit(True, [])
        return

    simulate = os.environ.get("SIMULATE_UPLOAD_FROM", "").strip()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=LOOKBACK_DAYS)
    candidates, simulated = {}, set()
    for creator, cid in channels.items():
        if not cid.startswith("UC"):
            continue
        try:
            resp = api_get("playlistItems", api_key, part="contentDetails",
                           playlistId="UU" + cid[2:], maxResults=ITEMS_PER_CHANNEL)
        except SystemExit as exc:
            log(f"[{creator}] check failed: {exc}")
            continue
        seen = set(trained.get(creator, set()))
        items = resp.get("items", [])
        if creator == simulate and items:
            # Test hook: forget the newest upload so it looks new.
            simulated.add(items[0]["contentDetails"]["videoId"])
            seen.discard(items[0]["contentDetails"]["videoId"])
            log(f"[{creator}] simulating a new upload: {items[0]['contentDetails']['videoId']}")
        fresh = 0
        for it in items:
            cd = it["contentDetails"]
            pub = cd.get("videoPublishedAt")
            if not pub or not (cutoff <= parse_ts(pub) <= now):
                continue
            if cd["videoId"] not in seen:
                candidates[cd["videoId"]] = creator
                fresh += 1
        log(f"[{creator}] {len(items)} recent items, {fresh} not in the model")

    if not candidates:
        log("no new uploads")
        emit(False, [])
        return

    # Same filter as training: public, finished (no live or upcoming
    # premiere), longer than MIN_DURATION_MIN. Shorts never trigger a run.
    details = api_get("videos", api_key, part="contentDetails,snippet,status",
                      id=",".join(list(candidates)[:50]))
    uploads = []
    for item in details.get("items", []):
        snip, st = item["snippet"], item.get("status", {})
        if snip.get("liveBroadcastContent", "none") != "none":
            continue
        if st.get("privacyStatus") != "public":
            continue
        dur = isodate.parse_duration(item["contentDetails"]["duration"]).total_seconds() / 60
        if dur <= MIN_DURATION_MIN:
            continue
        uploads.append({"creator": candidates[item["id"]], "video_id": item["id"],
                        "title": snip.get("title", "")[:120],
                        "published": snip.get("publishedAt", ""),
                        **({"simulated": True} if item["id"] in simulated else {})})
    for u in uploads:
        log(f"NEW: {u['creator']} {u['video_id']} {u['published']} {u['title']}")
    if not uploads:
        log("only shorts / live / non-public items: nothing to train on")
    emit(bool(uploads), uploads)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "metadata.json")
