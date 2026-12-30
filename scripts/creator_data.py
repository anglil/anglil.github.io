"""
Channel list and YouTube Data API access for the creator predictor.

Torch-free on purpose: the corpus dump and the labelling checks import this
without pulling in the training stack.
"""
import os
from datetime import datetime

MIN_VIDEOS = 10
MIN_DURATION_MIN = 3.1
# Experiments only (walk_forward.py, WF_SCOPE=data): also return the short
# uploads, marked "short": True. Training never sets this.
KEEP_SHORTS = os.environ.get("KEEP_SHORTS") == "1"

# Either a UC... channel id or {"handle": "..."} resolved against the API.
# Handles are resolved at runtime; any that fail to resolve, or that have fewer
# than MIN_VIDEOS, are skipped and logged rather than aborting the run. Check
# the resolution log before trusting a new entry: a mistyped handle falls back
# to search and can bind to the wrong channel.
CREATORS = {
    "simon_wilson": "UCQCrKxBj5Id79syQEsY2Qxg",
    "timmy_karter": "UC29Cfp-srhuP40b9YD-Q4oA",
    "gifgas": "UC8iPVSFr42KUFf8DKsmnvSw",
    "sabbatical": {"handle": "SabbaticalTommy"},
    "shiey": {"handle": "shiey"},
    "harry_jaggard": {"handle": "harryjaggardtravel"},
    "dale_philip": {"handle": "Dale_Philip"},
    "khoa_pug": {"handle": "KhoaPug_solotrip"},
    "fayssal": {"handle": "FayssalVlog"},
    "drew_binsky": {"handle": "drewbinsky"},
    "indigo_traveller": {"handle": "indigotraveller"},
    "bald_and_bankrupt": {"handle": "baldandbankrupt"},
    "eva_zu_beck": {"handle": "EvaZuBeck"},
    "gabriel_traveler": {"handle": "gabrieltraveler"},
    "kara_and_nate": {"handle": "karaandnate"},
    "itchy_boots": {"handle": "itchyboots"},
    "harald_baldr": {"handle": "HaraldBaldr"},
    # Added Dec 2026, training only: more off-the-beaten-path channels, so the
    # model sees more country-to-country moves. Ids checked on each channel page.
    "kurt_caz": "UC29vLPlafHcsqZu3L-Rk_pA",              # @KurtCaz
    "world_nomac": "UCpL_tis0ertYh2DSOiCm51g",           # @worldnomac
    "mike_okay": "UCpp3cHR9TWVyXqL1AVw4XkA",             # @mikeokay
    "volpe": "UCcPVzEbEIv1GUl_c4owKuhg",                 # @VolpeWhereAreYou
    "fearless_and_far": "UC_DmOS_FBvO4H27U7X0OtRg",      # @fearlessandfar
    "best_ever_food_review": "UCcAd5Np7fO8SeejB1FVKcYw", # @BestEverFoodReviewShow
    "joe_hattab": "UCe6eisvsctSPvBhmincn6kA",            # @JoeHattab
    "backpacker_ben": "UC7McxlM5qJVjqLBRYcHyylg",        # @BackpackerBen
    "lord_miles": "UC0dbzuSRwNiZXfWK05epKUQ",            # @LordMiles
    "dutch_travel_maniac": "UCHFlmhzqSTZf8kjCpI5Y4NA",   # @DutchTravelManiac
    "jacob_laukaitis": "UC6am0tFqAQVqYwF2YV31zZQ",       # @jacoblaukaitis (inactive since ~2020)
    # Added Dec 30 2026, shown on the page. Ids read from each channel page.
    "cameron_mye": "UC9ytq424-N0j3o4u0RDXqTA",           # @cameronmye
    "roy_unemployed": "UCe6ryX5B6TPj4Fl_aDpnmgQ",        # @RoyUnemployed
}
# The channels trained on before Dec 2026, for like-for-like comparisons.
ORIGINAL_CREATORS = ["simon_wilson", "timmy_karter", "gifgas", "sabbatical", "shiey",
                     "harry_jaggard", "dale_philip", "khoa_pug", "fayssal", "drew_binsky",
                     "indigo_traveller", "bald_and_bankrupt", "eva_zu_beck",
                     "gabriel_traveler", "kara_and_nate", "itchy_boots", "harald_baldr"]

# Which channels the page offers. Training still uses every creator above:
# generalisation comes from the breadth of the creator embedding, so cutting
# the training set down to the ones on display would work against the reason
# for showing them.
DISPLAY_CREATORS = ["simon_wilson", "timmy_karter", "gifgas", "sabbatical",
                    "bald_and_bankrupt", "harald_baldr", "cameron_mye", "roy_unemployed"]


def api_get(path: str, api_key: str, **params):
    """YouTube API call that fails with the API's own message, not a KeyError."""
    import requests                      # only needed when actually fetching
    params["key"] = api_key
    resp = requests.get(f"https://www.googleapis.com/youtube/v3/{path}",
                        params=params, timeout=20)
    try:
        body = resp.json()
    except ValueError:
        raise SystemExit(f"YouTube API {path}: non-JSON reply (HTTP {resp.status_code})")
    if "error" in body:
        err = body["error"]
        reasons = ", ".join(d.get("reason", "?") for d in err.get("errors", []))
        raise SystemExit(
            f"YouTube API {path} failed: HTTP {err.get('code')} {err.get('message')} "
            f"[{reasons}]\nCheck the YOUTUBE_API_KEY repository secret and that "
            f"YouTube Data API v3 is enabled for that key's project."
        )
    return body


def require_api_key() -> str:
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise SystemExit(
            "YOUTUBE_API_KEY is empty or unset.\n"
            "Add it at: Settings > Secrets and variables > Actions > New repository secret\n"
            "Name it exactly YOUTUBE_API_KEY, with a YouTube Data API v3 key."
        )
    return api_key


def resolve_channel_id(spec, api_key: str) -> str:
    if isinstance(spec, str):
        return spec
    handle = spec["handle"]
    resp = api_get("channels", api_key, part="id", forHandle=handle)
    items = resp.get("items") or []
    if items:
        return items[0]["id"]
    search = api_get("search", api_key, part="snippet", q=handle,
                     type="channel", maxResults=1)
    hits = search.get("items") or []
    if not hits:
        raise SystemExit(f"Could not resolve channel handle @{handle}")
    return hits[0]["snippet"]["channelId"]


def fetch_raw_videos(channel_id: str, api_key: str, field_coverage=None) -> list[dict]:
    """Every long-form upload on a channel, as a flat record, oldest first.

    Keeps the raw text and the uploader-declared location fields; labelling
    happens downstream so it can be re-run without re-fetching.
    """
    import isodate
    ch = api_get("channels", api_key, part="contentDetails", id=channel_id)
    if not ch.get("items"):
        raise SystemExit(f"Channel {channel_id} returned no items -- wrong id, or "
                         f"the channel is unavailable.")
    uploads_id = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

    video_ids, page_token = [], None
    while True:
        pl = api_get("playlistItems", api_key, part="contentDetails",
                     playlistId=uploads_id, maxResults=50,
                     **({"pageToken": page_token} if page_token else {}))
        video_ids.extend(i["contentDetails"]["videoId"] for i in pl.get("items", []))
        page_token = pl.get("nextPageToken")
        if not page_token:
            break

    records = []
    for idx in range(0, len(video_ids), 50):
        v = api_get("videos", api_key,
                    part="snippet,contentDetails,recordingDetails,statistics",
                    id=",".join(video_ids[idx: idx + 50]))
        for item in v.get("items", []):
            snip = item["snippet"]
            dur_min = isodate.parse_duration(
                item["contentDetails"]["duration"]).total_seconds() / 60.0
            if dur_min <= MIN_DURATION_MIN and not KEEP_SHORTS:
                continue
            rec = item.get("recordingDetails", {}) or {}
            geo = rec.get("location") or {}
            has_geo = "latitude" in geo and "longitude" in geo
            st = item.get("statistics", {}) or {}
            if field_coverage is not None:
                field_coverage["_total"] += 1
                for field, present in (
                    ("snippet.tags", bool(snip.get("tags"))),
                    ("recordingDetails.location", has_geo),
                    ("recordingDetails.locationDescription",
                     bool(rec.get("locationDescription"))),
                    ("recordingDetails.recordingDate", bool(rec.get("recordingDate"))),
                ):
                    if present:
                        field_coverage[field] += 1
            records.append({
                "video_id": item["id"],
                "published": snip["publishedAt"],
                "title": snip["title"],
                "description": (snip.get("description") or "")[:2500],
                "tags": snip.get("tags", []) or [],
                "duration_min": round(dur_min, 1),
                "views": int(st.get("viewCount", 0) or 0),
                "geo": [float(geo["latitude"]), float(geo["longitude"])] if has_geo else None,
                "location_description": rec.get("locationDescription") or None,
                "recording_date": rec.get("recordingDate") or None,
                **({"short": True} if dur_min <= MIN_DURATION_MIN else {}),
            })

    records.sort(key=lambda r: r["published"])
    return records


def published_dt(rec) -> datetime:
    return datetime.fromisoformat(rec["published"].replace("Z", "+00:00"))
