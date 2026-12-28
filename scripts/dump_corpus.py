"""
Export the raw upload corpus (public YouTube metadata) to a gzipped JSON file.

Used by the workflow's `dump` mode so labelling and baselines can be worked on
offline without re-hitting the API. Not part of the weekly retrain.

Run:  YOUTUBE_API_KEY=... python scripts/dump_corpus.py out.json.gz
"""
import gzip
import json
import sys
from collections import Counter
from datetime import datetime, timezone

from creator_data import CREATORS, fetch_raw_videos, require_api_key, resolve_channel_id


def main(out_path: str):
    api_key = require_api_key()
    coverage = Counter()
    corpus = {"dumped_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
              "creators": {}}
    for name, spec in CREATORS.items():
        try:
            cid = resolve_channel_id(spec, api_key)
            vids = fetch_raw_videos(cid, api_key, coverage)
        except SystemExit as exc:
            print(f"[{name}] SKIPPED: {exc}", flush=True)
            continue
        print(f"[{name}] {cid}: {len(vids)} long-form uploads", flush=True)
        corpus["creators"][name] = {"channel_id": cid, "videos": vids}
    total = coverage.pop("_total", 0) or 1
    for field, n in sorted(coverage.items(), key=lambda kv: -kv[1]):
        print(f"  {n / total:5.1%}  {field}")
    with gzip.open(out_path, "wt", encoding="utf-8") as f:
        json.dump(corpus, f, ensure_ascii=False)
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "corpus.json.gz")
