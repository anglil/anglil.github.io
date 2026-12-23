"""
Unified next-video predictor for four travel channels.

Sequence model (GRU) over a sliding window of the last W videos, predicting the
next video's country and the days until it is published. Creator identity is an
embedding, so this is one shared model, not four.

Held-out protocol:
  * "last video" test  -- the final window of each channel (4 examples total).
    This is what was asked for. Four points is a demo, not a measurement; the
    confidence interval on 4 Bernoulli trials spans most of [0,1].
  * "tail" test        -- the last 15% of each channel's windows. Same temporal
    discipline, enough examples to mean something. Read this one.
Both are strictly chronological: no window from the tail is ever trained on.

Run:  YOUTUBE_API_KEY=... python scripts/train_and_export.py
"""
import json
import math
import os
import re
from collections import Counter

FIELD_COVERAGE = Counter()
from datetime import datetime, timezone
from pathlib import Path

import isodate
import datetime as _dt
import numpy as np
import pycountry
import requests
import torch
import torch.nn as nn
from sentence_transformers import SentenceTransformer

OUT_DIR = Path("creator-predictor")
OUT_DIR.mkdir(parents=True, exist_ok=True)

CONTEXT = 16            # videos of history the decoder attends over
MIN_VIDEOS = 10
MIN_DURATION_MIN = 3.1
SEED = 17

# Either a UC... channel id or {"handle": "..."} resolved against the API.
# With 4 creators the creator embedding has 4 points and cannot generalise
# across personalities. These are handle-resolved at runtime; any that fail to
# resolve, or that have fewer than MIN_VIDEOS, are skipped and logged rather
# than aborting the run. Check the resolution log before trusting a new entry:
# a mistyped handle falls back to search and can bind to the wrong channel.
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
}

# Which channels the page offers. Training still uses every creator above:
# generalisation comes from the breadth of the creator embedding, so cutting
# the training set down to the six on display would work against the reason
# for showing them.
DISPLAY_CREATORS = ["simon_wilson", "timmy_karter", "gifgas", "sabbatical",
                    "bald_and_bankrupt", "harald_baldr"]

HALFLIFE_DAYS = 365.0   # recency weighting: a 1-year-old example counts half
N_FOLDS = 4             # rolling-origin evaluation

# Country centroids. Anything matched but absent here still becomes a class;
# it just gets a (0,0) geo feature and is counted in `missing_centroids`.
COUNTRY_CENTROIDS = {
    "UNK": (0.0, 0.0),
    "GBR": (55.37, -3.43), "IRL": (53.41, -8.24), "USA": (37.09, -95.71),
    "CAN": (56.13, -106.35), "MEX": (23.63, -102.55), "GTM": (15.78, -90.23),
    "PAN": (8.54, -80.78), "COL": (4.57, -74.30), "VEN": (6.42, -66.59),
    "ECU": (-1.83, -78.18), "PER": (-9.19, -75.02), "BOL": (-16.29, -63.59),
    "BRA": (-14.24, -51.93), "ARG": (-38.42, -63.62), "CHL": (-35.68, -71.54),
    "HTI": (18.97, -72.29), "CUB": (21.52, -77.78), "DOM": (18.74, -70.16),
    "ESP": (40.46, -3.75), "PRT": (39.40, -8.22), "FRA": (46.23, 2.21),
    "BEL": (50.50, 4.47), "NLD": (52.13, 5.29), "LUX": (49.82, 6.13),
    "DEU": (51.17, 10.45), "CHE": (46.82, 8.23), "AUT": (47.52, 14.55),
    "ITA": (41.87, 12.57), "MLT": (35.94, 14.38), "GRC": (39.07, 21.82),
    "POL": (51.92, 19.15), "CZE": (49.82, 15.47), "SVK": (48.67, 19.70),
    "HUN": (47.16, 19.50), "ROU": (45.94, 24.97), "BGR": (42.73, 25.49),
    "SRB": (44.02, 21.01), "HRV": (45.10, 15.20), "BIH": (43.92, 17.68),
    "MNE": (42.71, 19.37), "ALB": (41.15, 20.17), "MKD": (41.61, 21.75),
    "SVN": (46.15, 14.99), "XKX": (42.60, 20.90), "UKR": (48.38, 31.17),
    "BLR": (53.71, 27.95), "MDA": (47.41, 28.37), "LTU": (55.17, 23.88),
    "LVA": (56.88, 24.60), "EST": (58.60, 25.01), "RUS": (61.52, 105.32),
    "NOR": (60.47, 8.47), "SWE": (60.13, 18.64), "FIN": (61.92, 25.75),
    "DNK": (56.26, 9.50), "ISL": (64.96, -19.02),
    "TUR": (38.96, 35.24), "GEO": (42.32, 43.36), "ARM": (40.07, 45.04),
    "AZE": (40.14, 47.58), "CYP": (35.13, 33.43),
    "MAR": (31.79, -7.09), "DZA": (28.03, 1.66), "TUN": (33.89, 9.54),
    "LBY": (26.34, 17.23), "EGY": (26.82, 30.80), "SDN": (12.86, 30.22),
    "ETH": (9.15, 40.49), "KEN": (-0.02, 37.91), "TZA": (-6.37, 34.89),
    "UGA": (1.37, 32.29), "RWA": (-1.94, 29.87), "ZAF": (-30.56, 22.94),
    "NAM": (-22.96, 18.49), "BWA": (-22.33, 24.68), "ZWE": (-19.02, 29.15),
    "MOZ": (-18.67, 35.53), "NGA": (9.08, 8.68), "GHA": (7.95, -1.02),
    "SEN": (14.50, -14.45), "MLI": (17.57, -4.00), "MRT": (21.01, -10.94),
    "SAU": (23.89, 45.08), "ARE": (23.42, 53.85), "OMN": (21.47, 55.98),
    "QAT": (25.35, 51.18), "KWT": (29.31, 47.48), "JOR": (30.59, 36.24),
    "LBN": (33.85, 35.86), "ISR": (31.05, 34.85), "PSE": (31.95, 35.23),
    "SYR": (34.80, 38.997), "IRQ": (33.22, 43.68), "IRN": (32.43, 53.69),
    "AFG": (33.94, 67.71), "PAK": (30.38, 69.35), "IND": (20.59, 78.96),
    "NPL": (28.39, 84.12), "BGD": (23.68, 90.36), "LKA": (7.87, 80.77),
    "KAZ": (48.02, 66.92), "UZB": (41.38, 64.59), "KGZ": (41.20, 74.77),
    "TJK": (38.86, 71.28), "TKM": (38.97, 59.56), "MNG": (46.86, 103.85),
    "CHN": (35.86, 104.20), "HKG": (22.32, 114.17), "TWN": (23.70, 120.96),
    "JPN": (36.20, 138.25), "KOR": (35.91, 127.77), "PRK": (40.34, 127.51),
    "THA": (15.87, 100.99), "VNM": (14.06, 108.28), "KHM": (12.57, 104.99),
    "LAO": (19.86, 102.50), "MMR": (21.91, 95.96), "MYS": (4.21, 101.98),
    "SGP": (1.35, 103.82), "IDN": (-0.79, 113.92), "PHL": (12.88, 121.77),
    "AUS": (-25.27, 133.78), "NZL": (-40.90, 174.89),
    # Matched in the first real run but previously missing, so their geo feature
    # was (0,0) -- a real point in the Gulf of Guinea, not a null.
    "MCO": (43.74, 7.42), "SLV": (13.79, -88.90), "HND": (15.20, -86.24),
    "NIC": (12.87, -85.21), "CRI": (9.75, -83.75), "PAN": (8.54, -80.78),
    "JAM": (18.11, -77.30), "TTO": (10.69, -61.22), "PRI": (18.22, -66.59),
    "GUY": (4.86, -58.93), "SUR": (3.92, -56.03), "BHR": (26.07, 50.56),
    "GNQ": (1.65, 10.27), "COD": (-4.04, 21.76), "SOM": (5.15, 46.20),
    "ERI": (15.18, 39.78), "TLS": (-8.87, 125.73), "FJI": (-17.71, 178.07),
    "ASM": (-14.27, -170.13), "ATA": (-75.25, -0.07),
}

# Country -> macro region. The target is this, not the country: 88 country
# classes over 738 training windows is ~8 examples each, and the model lost to
# a persistence baseline on every one of them.
_REGION_MEMBERS = {
    "west_europe": "GBR IRL FRA BEL NLD LUX DEU CHE AUT MCO",
    "south_europe": "ESP PRT ITA GRC MLT CYP",
    "balkans": "HRV SVN SRB BIH MNE ALB MKD BGR ROU XKX",
    "east_europe": "POL CZE SVK HUN UKR BLR MDA LTU LVA EST RUS",
    "nordic": "NOR SWE FIN DNK ISL",
    "caucasus_turkey": "TUR GEO ARM AZE",
    "central_asia": "KAZ UZB KGZ TJK TKM MNG AFG",
    "middle_east": "SAU ARE OMN QAT KWT BHR JOR LBN ISR PSE SYR IRQ IRN",
    "north_africa": "MAR DZA TUN LBY EGY SDN MRT",
    "subsaharan_africa": "ETH KEN TZA UGA RWA ZAF NAM BWA ZWE MOZ NGA GHA SEN "
                         "MLI GNQ COD SOM ERI",
    "south_asia": "IND PAK NPL BGD LKA",
    "east_asia": "CHN HKG TWN JPN KOR PRK",
    "southeast_asia": "THA VNM KHM LAO MMR MYS SGP IDN PHL TLS",
    "north_america": "USA CAN",
    "latin_america": "MEX GTM PAN COL VEN ECU PER BOL BRA ARG CHL HTI CUB DOM "
                     "SLV HND NIC CRI JAM TTO PRI GUY SUR",
    "oceania": "AUS NZL FJI ASM",
    "polar": "ATA",
}
COUNTRY_TO_REGION = {
    iso: region for region, codes in _REGION_MEMBERS.items() for iso in codes.split()
}
REGION_NAMES = {
    "west_europe": "Western Europe", "south_europe": "Southern Europe",
    "balkans": "Balkans", "east_europe": "Eastern Europe", "nordic": "Nordics",
    "caucasus_turkey": "Caucasus & Turkey", "central_asia": "Central Asia",
    "middle_east": "Middle East", "north_africa": "North Africa",
    "subsaharan_africa": "Sub-Saharan Africa", "south_asia": "South Asia",
    "east_asia": "East Asia", "southeast_asia": "Southeast Asia",
    "north_america": "North America", "latin_america": "Latin America",
    "oceania": "Oceania", "polar": "Polar", "UNK": "Unknown / Multi-Region",
    "OTHER": "Other",
}


def region_of(iso3: str) -> str:
    if iso3 == "UNK":
        return "UNK"
    return COUNTRY_TO_REGION.get(iso3, "OTHER")


def haversine(lat1, lon1, lat2, lon2):
    """Great-circle km. Mirrored in index.html; keep the two in step."""
    p = math.pi / 180.0
    h = (0.5 - math.cos((lat2 - lat1) * p) / 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2)
    return 12742.0 * math.asin(math.sqrt(max(0.0, min(1.0, h))))

CITY_OR_REGION_ALIASES = {
    "london": "GBR", "british": "GBR", "england": "GBR", "scotland": "GBR",
    "wales": "GBR", "uk": "GBR", "manchester": "GBR", "liverpool": "GBR",
    "america": "USA", "boston": "USA", "san diego": "USA", "louisiana": "USA",
    "texas": "USA", "alaska": "USA", "disney world": "USA", "new york": "USA",
    "new jersey": "USA", "chicago": "USA", "detroit": "USA", "miami": "USA",
    "tijuana": "MEX", "sinaloa": "MEX", "culiacan": "MEX", "chihuahua": "MEX",
    "medellin": "COL", "medellín": "COL", "bogota": "COL",
    "buenos aires": "ARG", "fuerte apache": "ARG", "patagonia": "ARG",
    "rio": "BRA", "sao paulo": "BRA", "amazon": "BRA",
    "ibiza": "ESP", "madrid": "ESP", "barcelona": "ESP", "canary": "ESP",
    "lisbon": "PRT", "porto": "PRT",
    "rome": "ITA", "milan": "ITA", "sicily": "ITA", "naples": "ITA",
    "paris": "FRA", "marseille": "FRA", "calais": "FRA",
    "berlin": "DEU", "hamburg": "DEU", "munich": "DEU", "leipzig": "DEU",
    "vienna": "AUT", "zurich": "CHE", "brussels": "BEL", "antwerp": "BEL",
    "amsterdam": "NLD", "rotterdam": "NLD",
    "warsaw": "POL", "krakow": "POL", "prague": "CZE", "budapest": "HUN",
    "belgrade": "SRB", "zagreb": "HRV", "sarajevo": "BIH", "adriatic": "HRV",
    "kosovo": "XKX", "pristina": "XKX", "skopje": "MKD", "tirana": "ALB",
    "bucharest": "ROU", "sofia": "BGR", "transnistria": "MDA",
    "kyiv": "UKR", "kiev": "UKR", "lviv": "UKR", "chernobyl": "UKR",
    "donbas": "UKR", "odesa": "UKR", "odessa": "UKR",
    "minsk": "BLR", "moscow": "RUS", "siberia": "RUS", "murmansk": "RUS",
    "birobidzhan": "RUS", "vladivostok": "RUS",
    "arctic circle": "NOR", "svalbard": "NOR", "lofoten": "NOR",
    "kiruna": "SWE", "reykjavik": "ISL",
    "istanbul": "TUR", "ankara": "TUR", "tbilisi": "GEO", "batumi": "GEO",
    "yerevan": "ARM", "baku": "AZE",
    "marrakech": "MAR", "marrakesh": "MAR", "casablanca": "MAR",
    "tangier": "MAR", "sahara": "MAR", "cairo": "EGY",
    "safari": "ZAF", "cape town": "ZAF", "johannesburg": "ZAF",
    "zanzibar": "TZA", "nairobi": "KEN", "kilimanjaro": "TZA",
    "dubai": "ARE", "abu dhabi": "ARE", "doha": "QAT", "riyadh": "SAU",
    "beirut": "LBN", "amman": "JOR", "jerusalem": "ISR",
    "tehran": "IRN", "kabul": "AFG", "karachi": "PAK", "lahore": "PAK",
    "delhi": "IND", "mumbai": "IND", "kashmir": "IND", "kolkata": "IND",
    "kathmandu": "NPL", "everest": "NPL",
    "almaty": "KAZ", "astana": "KAZ", "tashkent": "UZB", "samarkand": "UZB",
    "bishkek": "KGZ", "dushanbe": "TJK", "ulaanbaatar": "MNG",
    "beijing": "CHN", "shanghai": "CHN", "xinjiang": "CHN", "tibet": "CHN",
    "urumqi": "CHN", "chengdu": "CHN", "guangzhou": "CHN",
    "hong kong": "HKG", "taipei": "TWN", "taiwan": "TWN",
    "north korea": "PRK", "pyongyang": "PRK", "dprk": "PRK",
    "south korea": "KOR", "seoul": "KOR",
    "tokyo": "JPN", "osaka": "JPN", "bangkok": "THA", "hanoi": "VNM",
    "saigon": "VNM", "phnom penh": "KHM", "yangon": "MMR",
    "jakarta": "IDN", "bali": "IDN", "manila": "PHL",
    "sydney": "AUS", "outback": "AUS", "melbourne": "AUS",
}

# Word-boundary matching already stops "Mali" firing on "Malibu" and "Chad" on
# "Chadwick", so this list is only for names whose *everyday* sense dominates
# the travel sense. Countries these four actually visit (China, India, Turkey,
# Georgia, Iran, Iraq, Peru, Oman, Laos, Cuba) must NOT be listed here.
NAME_MATCH_BLOCKLIST = {
    "TCD",  # Chad -- given name
    "JEY",  # Jersey -- New Jersey, jersey the garment
    "GIN",  # Guinea -- guinea pig, Papua New Guinea
    "NER",  # Niger -- river, and collides with Nigeria
    "REU", "MYT", "SGS", "ATF", "UMI",  # tiny territories, noise only
}

_WORD_SPLIT = re.compile(r"[^a-z0-9]+")


def _normalize(text: str) -> str:
    return " " + " ".join(w for w in _WORD_SPLIT.split(text.lower()) if w) + " "


def _phrase_in(haystack_padded: str, phrase: str) -> bool:
    """Word-boundary containment; both sides already normalized and padded."""
    return f" {phrase} " in haystack_padded


# Longest phrases first so "north korea" wins over "korea", "new jersey" over "jersey".
_ALIAS_ORDER = sorted(CITY_OR_REGION_ALIASES.items(), key=lambda kv: -len(kv[0]))
_COUNTRY_NAME_ORDER = sorted(
    (
        (_normalize(c.name).strip(), c.alpha_3)
        for c in pycountry.countries
        if c.alpha_3 not in NAME_MATCH_BLOCKLIST and len(c.name) >= 4
    ),
    key=lambda kv: -len(kv[0]),
)


def decode_flag_emoji_iso3(text: str) -> str | None:
    chars = list(text)
    for i in range(len(chars) - 1):
        c1, c2 = ord(chars[i]), ord(chars[i + 1])
        if 0x1F1E6 <= c1 <= 0x1F1FF and 0x1F1E6 <= c2 <= 0x1F1FF:
            alpha2 = chr(c1 - 0x1F1E6 + ord("A")) + chr(c2 - 0x1F1E6 + ord("A"))
            match = pycountry.countries.get(alpha_2=alpha2)
            if match:
                return match.alpha_3
    return None


def _scan_field(text: str) -> str | None:
    """Flag emoji > alias phrase > full country name. All word-boundary matched."""
    if not text:
        return None
    flag = decode_flag_emoji_iso3(text)
    if flag:
        return flag
    padded = _normalize(text)
    for alias, iso3 in _ALIAS_ORDER:
        if _phrase_in(padded, _normalize(alias).strip()):
            return iso3
    for name, iso3 in _COUNTRY_NAME_ORDER:
        if _phrase_in(padded, name):
            return iso3
    return None


def extract_country_iso3(title: str, description: str = "", tags: str = "") -> str:
    """Title first, then tags, then the whole description.

    The previous version read the title plus only the first two description
    lines and ignored tags completely, which left 23% of all videos and 42% of
    one channel unresolved. Travel channels routinely put the place in the tag
    list or further down the description, below the socials boilerplate.
    """
    for field in (title, tags, (description or "")[:2000]):
        hit = _scan_field(field)
        if hit:
            return hit
    return "UNK"


def api_get(path: str, api_key: str, **params):
    """YouTube API call that fails with the API's own message, not a KeyError."""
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


def fetch_channel_videos(channel_id: str, api_key: str) -> list[dict]:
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
                    part="snippet,contentDetails,recordingDetails,statistics,"
                         "topicDetails,status,liveStreamingDetails",
                    id=",".join(video_ids[idx: idx + 50]))
        for item in v.get("items", []):
            snip = item["snippet"]
            dur_min = isodate.parse_duration(
                item["contentDetails"]["duration"]).total_seconds() / 60.0
            if dur_min <= MIN_DURATION_MIN:
                continue
            # One clock for the whole series. Mixing recordingDate into the
            # timeline makes every gap that spans the boundary part edit-lag and
            # part upload schedule; recordingDate is kept only as a side signal.
            published = datetime.fromisoformat(
                snip["publishedAt"].replace("Z", "+00:00"))
            rec = item.get("recordingDetails", {}) or {}
            rec_raw = rec.get("recordingDate")
            # Which fields YouTube actually populates for other people's
            # videos, counted over the real corpus rather than assumed.
            cd_all, st = item["contentDetails"], item.get("statistics", {}) or {}
            for field, present in (
                ("snippet.tags", bool(snip.get("tags"))),
                ("snippet.defaultAudioLanguage", bool(snip.get("defaultAudioLanguage"))),
                ("snippet.defaultLanguage", bool(snip.get("defaultLanguage"))),
                ("snippet.thumbnails.high", bool((snip.get("thumbnails") or {}).get("high"))),
                ("snippet.categoryId", bool(snip.get("categoryId"))),
                ("contentDetails.caption==true", cd_all.get("caption") == "true"),
                ("contentDetails.regionRestriction", bool(cd_all.get("regionRestriction"))),
                ("recordingDetails.recordingDate", bool(rec.get("recordingDate"))),
                ("recordingDetails.location", bool(rec.get("location"))),
                ("recordingDetails.locationDescription", bool(rec.get("locationDescription"))),
                ("topicDetails.topicCategories", bool((item.get("topicDetails") or {}).get("topicCategories"))),
                ("statistics.viewCount", "viewCount" in st),
                ("statistics.commentCount", "commentCount" in st),
                ("liveStreamingDetails", bool(item.get("liveStreamingDetails"))),
            ):
                FIELD_COVERAGE["_total"] += 1 if field == "snippet.tags" else 0
                if present:
                    FIELD_COVERAGE[field] += 1
            tags = " ".join(snip.get("tags", []) or [])
            country = extract_country_iso3(snip["title"], snip.get("description", ""), tags)
            # Uploader-declared coordinates, present on ~50% of these videos.
            # Real geography beats a country centroid guessed from the title.
            geo = rec.get("location") or {}
            has_geo = "latitude" in geo and "longitude" in geo
            lat, lon = (COUNTRY_CENTROIDS.get(country, (0.0, 0.0))
                        if not has_geo else (geo["latitude"], geo["longitude"]))
            records.append({
                "title": snip["title"],
                "description": snip.get("description", ""),
                "tags": tags,
                "timestamp": published,
                "recording_date": rec_raw,
                "duration_min": round(dur_min, 1),
                "country": country,
                "region": region_of(country),
                "lat": float(lat), "lon": float(lon),
                "has_geo": 1.0 if has_geo else 0.0,
                "views": int(st.get("viewCount", 0) or 0),
            })

    records.sort(key=lambda r: r["timestamp"])
    return records


class UnifiedCreatorPredictor(nn.Module):
    """Decoder-only transformer over a creator's trajectory.

    Next-region prediction framed the way a decoder LM does next-token
    prediction: region ids are the tokens, causal self-attention reads the
    whole trajectory so far, and the creator embedding is added at every
    position so one model carries four different travel personalities.

    This replaces a GRU over a 5-video window. That window truncated the
    signal that most plainly predicts a move -- how many consecutive videos
    the creator has already published from the current region -- so the model
    could never learn "this one is due to end".

    The output head keeps the stay/move decomposition: P(stay) is explicit and
    the destination distribution cannot select the current region, which makes
    persistence the floor rather than something to rediscover.

    Emits log-probabilities. softmax(log p) == p, so the page's softmax is
    still correct.
    """

    def __init__(self, num_creators: int, num_locs: int, num_regions: int,
                 country_to_region_idx, sem_dim: int = 384, d_model: int = 48,
                 n_heads: int = 4, n_layers: int = 2, dropout: float = 0.4):
        super().__init__()
        self.num_regions = num_regions
        self.loc_emb = nn.Embedding(num_locs, d_model)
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
        self.move_head = nn.Linear(d_model, num_regions)
        self.gap_head = nn.Linear(d_model, 1)
        # Finite rather than -inf: ONNX softmax handles a large negative
        # cleanly, and the causal diagonal is always unmasked so no row is
        # fully suppressed.
        causal = torch.triu(torch.full((CONTEXT, CONTEXT), -1.0e4), diagonal=1)
        self.register_buffer("causal", causal)
        self.register_buffer("c2r", torch.as_tensor(country_to_region_idx,
                                                    dtype=torch.long))

    def forward(self, creator_ids, loc_ids, semantics, num_feats):
        bsz, win = loc_ids.shape
        pos = torch.arange(win, device=loc_ids.device).unsqueeze(0)
        x = (self.loc_emb(loc_ids)
             + self.creator_emb(creator_ids).unsqueeze(1)
             + self.pos_emb(pos)
             + self.sem_proj(semantics)
             + self.num_proj(num_feats))
        x = self.blocks(self.in_drop(x), mask=self.causal)
        h = self.norm(x[:, -1])

        cur_region = self.c2r[loc_ids[:, -1]]
        ar = torch.arange(self.num_regions, device=loc_ids.device)
        is_cur = ar.unsqueeze(0) == cur_region.unsqueeze(1)

        stay_logit = self.stay_head(h)
        log_p_stay = nn.functional.logsigmoid(stay_logit)
        log_p_move = nn.functional.logsigmoid(-stay_logit)
        move_logits = self.move_head(h).masked_fill(is_cur, -1.0e4)
        log_move = log_p_move + nn.functional.log_softmax(move_logits, dim=-1)
        log_probs = torch.where(is_cur, log_p_stay.expand_as(log_move), log_move)
        return log_probs, self.gap_head(h).squeeze(-1)


NUM_FEATURES = 11


def step_features(vids, gaps):
    """Per-video numeric vector. Must stay byte-identical to the browser's
    construction in creator-predictor/index.html -- NUM_FEATURES is published
    in metadata.json so the two cannot silently drift apart."""
    feats, dwell = [], 0
    for i, v in enumerate(vids):
        if i > 0 and vids[i]["region"] == vids[i - 1]["region"]:
            dwell += 1
        else:
            dwell = 0
        moved = (haversine(vids[i - 1]["lat"], vids[i - 1]["lon"], v["lat"], v["lon"])
                 if i > 0 else 0.0)
        doy = v["timestamp"].timetuple().tm_yday
        ang = 2.0 * math.pi * doy / 365.25
        feats.append([
            v["lat"] / 90.0,
            v["lon"] / 180.0,
            math.log1p(gaps[i]),
            math.log1p(v["duration_min"]),
            math.sin(ang),
            math.cos(ang),
            # How many consecutive videos in this region. A move becomes due
            # as this grows -- a 5-step window truncated exactly this signal.
            math.log1p(dwell),
            math.log1p(moved) / 10.0,
            v["has_geo"],
            math.log1p(v["views"]) / 20.0,
            0.0,                      # is_pad, set to 1.0 on left-padding
        ])
    return feats


def pd_timedelta_days(days):
    return _dt.timedelta(days=max(1.0, days))


def recency_weights(rows):
    """Exponential decay toward the newest example in the set.

    Measured move rate rises 23% -> 43% across the timeline, so these channels
    travel more now than they used to. Weighting two-year-old behaviour equally
    fits a personality that no longer holds.
    """
    newest = max(r["date"] for r in rows)
    ages = np.array([(newest - r["date"]).total_seconds() / 86400.0 for r in rows])
    return torch.tensor(0.5 ** (ages / HALFLIFE_DAYS), dtype=torch.float32)


def fit_model(train_rows, val_rows, dims, unk_idx, weighted=True,
              max_epochs=200, seed=SEED, quiet=False):
    torch.manual_seed(seed)
    model = UnifiedCreatorPredictor(*dims)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-1)
    nll = nn.NLLLoss(ignore_index=unk_idx, reduction="none")
    huber = nn.SmoothL1Loss(reduction="none")

    tr = to_tensors(train_rows)
    va = to_tensors(val_rows) if val_rows else None     # hoisted out of the loop
    w = (recency_weights(train_rows) if weighted
         else torch.ones(len(train_rows), dtype=torch.float32))
    n_train, batch = len(train_rows), 64
    best_state, best_score, patience, best_epoch = None, -1.0, 0, max_epochs

    for epoch in range(max_epochs):
        model.train()
        perm = torch.randperm(n_train)
        for i in range(0, n_train, batch):
            sel = perm[i:i + batch]
            opt.zero_grad()
            logits, pred_gap = model(tr[0][sel], tr[1][sel], tr[2][sel], tr[3][sel])
            ws = w[sel]
            loss_vec = nll(logits, tr[4][sel]) + 0.5 * huber(pred_gap, tr[5][sel])
            loss = (loss_vec * ws).sum() / ws.sum().clamp(min=1e-6)
            if torch.isfinite(loss):
                loss.backward()
                opt.step()

        if va is not None and (epoch + 1) % 5 == 0:
            model.eval()
            with torch.no_grad():
                lg = model(va[0], va[1], va[2], va[3])[0]
            yl = va[4]
            keep = yl != unk_idx
            score = (float((lg[keep].argmax(-1) == yl[keep]).float().mean())
                     if bool(keep.any()) else 0.0)
            if score > best_score:
                best_score, patience, best_epoch = score, 0, epoch + 1
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                patience += 1
                if patience >= 8:
                    if not quiet:
                        print(f"    early stop at epoch {epoch + 1}")
                    break
    if best_state:
        model.load_state_dict(best_state)
    return model, best_epoch


def date_split(rows, frac):
    """Chronological cut by publication date, not by per-creator position."""
    ordered = sorted(rows, key=lambda r: r["date"])
    cut = max(1, int(len(ordered) * frac))
    return ordered[:cut], ordered[cut:]


def build_forecast_input(vids, embs, c_idx, loc_to_idx, gaps):
    """The window ending at the newest video, predicting the one not yet posted."""
    step_num = step_features(vids, gaps)
    pad_num = [0.0] * (NUM_FEATURES - 1) + [1.0]
    end = len(vids)
    start = max(0, end - CONTEXT)
    n_pad = CONTEXT - (end - start)
    locs = [loc_to_idx["UNK"]] * n_pad + [loc_to_idx[vids[k]["country"]]
                                          for k in range(start, end)]
    nums = [pad_num] * n_pad + step_num[start:end]
    sems = [np.zeros_like(embs[0])] * n_pad + [embs[k] for k in range(start, end)]
    return (torch.tensor([c_idx], dtype=torch.long),
            torch.tensor([locs], dtype=torch.long),
            torch.tensor(np.asarray([sems]), dtype=torch.float32),
            torch.tensor([nums], dtype=torch.float32))


def build_examples(vids, embs, c_idx, loc_to_idx, reg_to_idx):
    gaps = [7.0] + [
        max(0.0, (vids[i]["timestamp"] - vids[i - 1]["timestamp"]).total_seconds() / 86400.0)
        for i in range(1, len(vids))
    ]
    step_num = step_features(vids, gaps)
    pad_num = [0.0] * (NUM_FEATURES - 1) + [1.0]
    pad_loc = loc_to_idx["UNK"]
    pad_sem = np.zeros_like(embs[0])

    out = []
    # Every video with a predecessor is a target, left-padded to CONTEXT so
    # short channels (gifgas has 37 videos) still contribute.
    for end in range(1, len(vids)):
        start = max(0, end - CONTEXT)
        n_pad = CONTEXT - (end - start)
        locs = [pad_loc] * n_pad + [loc_to_idx[vids[k]["country"]] for k in range(start, end)]
        nums = [pad_num] * n_pad + step_num[start:end]
        sems = ([pad_sem] * n_pad) + [embs[k] for k in range(start, end)]
        out.append({
            "creator": c_idx,
            "locs": locs,
            "sem": np.asarray(sems),
            "num": nums,
            # Input keeps country resolution (France->Belgium differs from
            # France->Spain); the target is the coarser region.
            "y_loc": reg_to_idx[vids[end]["region"]],
            "y_gap": math.log1p(gaps[end]),
            "prev_loc": reg_to_idx[vids[end - 1]["region"]],
            "raw_gap": gaps[end],
            "date": vids[end]["timestamp"],
        })
    return out, gaps


def to_tensors(rows):
    return (
        torch.tensor([r["creator"] for r in rows], dtype=torch.long),
        torch.tensor([r["locs"] for r in rows], dtype=torch.long),
        torch.tensor(np.array([r["sem"] for r in rows]), dtype=torch.float32),
        torch.tensor(np.array([r["num"] for r in rows]), dtype=torch.float32),
        torch.tensor([r["y_loc"] for r in rows], dtype=torch.long),
        torch.tensor([r["y_gap"] for r in rows], dtype=torch.float32),
    )


def evaluate(model, rows, unk_idx, label):
    if not rows:
        return {}
    c, l, s, n, yl, yg = to_tensors(rows)
    model.eval()
    with torch.no_grad():
        logits, pred_gap = model(c, l, s, n)

    # UNK is a label-extraction failure, not a place. Scoring it rewards the
    # model for predicting "I don't know", so metrics cover resolved targets only.
    keep = (yl != unk_idx)
    n_scored = int(keep.sum())
    res = {"n": len(rows), "n_scored": n_scored}
    if n_scored:
        lg, y = logits[keep], yl[keep]
        res["top1"] = round(float((lg.argmax(-1) == y).float().mean()), 4)
        k = min(3, lg.shape[-1])
        res["top3"] = round(
            float((lg.topk(k, -1).indices == y.unsqueeze(-1)).any(-1).float().mean()), 4)
        prev = torch.tensor([r["prev_loc"] for r in rows])[keep]
        res["persistence_top1"] = round(float((prev == y).float().mean()), 4)

        # Top-1 accuracy cannot tell "learned nothing" from "learned something
        # that never wins the argmax". P(stay) is the model's own probability
        # on the current region; its AUC against whether the creator actually
        # stayed says whether the move signal exists at all.
        p_stay = logits[keep].gather(1, prev.unsqueeze(1)).squeeze(1).exp()
        stayed = (prev == y).float()
        n_pos, n_neg = float(stayed.sum()), float((1 - stayed).sum())
        if n_pos > 0 and n_neg > 0:
            order = torch.argsort(p_stay)
            ranks = torch.empty_like(order, dtype=torch.float)
            ranks[order] = torch.arange(1, len(p_stay) + 1, dtype=torch.float)
            auc = (ranks[stayed.bool()].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)
            res["stay_auc"] = round(float(auc), 4)
            res["move_rate"] = round(float(n_neg / (n_pos + n_neg)), 4)
            res["p_stay_mean"] = round(float(p_stay.mean()), 4)
            res["p_stay_min"] = round(float(p_stay.min()), 4)
    res["gap_mae_days"] = round(
        float((torch.expm1(pred_gap) - torch.expm1(yg)).abs().mean()), 2)
    print(f"  {label:18} n={res['n']:4d} scored={n_scored:4d} " + " ".join(
        f"{k}={v}" for k, v in res.items() if k not in ("n", "n_scored")))
    return res


def main():
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise SystemExit(
            "YOUTUBE_API_KEY is empty or unset.\n"
            "Add it at: Settings > Secrets and variables > Actions > New repository secret\n"
            "Name it exactly YOUTUBE_API_KEY, with a YouTube Data API v3 key."
        )
    embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

    creator_names = list(CREATORS)
    per_creator_vids, missing_centroids = {}, Counter()

    for name in list(creator_names):
        try:
            cid = resolve_channel_id(CREATORS[name], api_key)
            vids = fetch_channel_videos(cid, api_key)
        except SystemExit as exc:
            print(f"[{name}] SKIPPED: {exc}", flush=True)
            creator_names.remove(name)
            continue
        if len(vids) < MIN_VIDEOS:
            print(f"[{name}] SKIPPED: only {len(vids)} long-form videos", flush=True)
            creator_names.remove(name)
            continue
        print(f"[{name}] resolved to {cid}", flush=True)
        unk = sum(1 for v in vids if v["country"] == "UNK")
        print(f"[{name}] {len(vids)} long-form videos, {unk} unresolved country "
              f"({unk / max(1, len(vids)):.0%})", flush=True)
        for v in vids:
            if v["country"] not in COUNTRY_CENTROIDS:
                missing_centroids[v["country"]] += 1
        per_creator_vids[name] = vids

    unresolved_samples = [v["title"][:70] for vids in per_creator_vids.values()
                          for v in vids if v["country"] == "UNK"][:12]
    if unresolved_samples:
        print("  sample titles still unresolved (next lever for the gazetteer):")
        for t in unresolved_samples:
            print(f"    - {t}")

    total_vids = FIELD_COVERAGE.pop("_total", 0) or 1
    print(f"\n  YouTube Data API field coverage over {total_vids} videos "
          f"(what is actually populated for other people's uploads):")
    for field, n in sorted(FIELD_COVERAGE.items(), key=lambda kv: -kv[1]):
        print(f"    {n / total_vids:5.1%}  {field}")
    print()

    if missing_centroids:
        print(f"  countries matched but with no centroid (geo feature = 0,0): "
              f"{dict(missing_centroids)}")

    seen = sorted({v["country"] for vids in per_creator_vids.values() for v in vids})
    loc_vocab = ["UNK"] + [c for c in seen if c != "UNK"]
    loc_to_idx = {c: i for i, c in enumerate(loc_vocab)}

    seen_reg = sorted({v["region"] for vids in per_creator_vids.values() for v in vids})
    reg_vocab = ["UNK"] + [r for r in seen_reg if r != "UNK"]
    reg_to_idx = {r: i for i, r in enumerate(reg_vocab)}
    unk_idx = reg_to_idx["UNK"]        # index into the TARGET vocabulary

    all_rows, last_rows, recent_sequences, forecast_inputs = [], [], {}, {}

    for c_idx, name in enumerate(creator_names):
        vids = per_creator_vids[name]
        texts = [f"{v['title']}. {v['tags']}. "
                 f"{' '.join(v['description'].splitlines()[:4])}" for v in vids]
        embs = embedder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        rows, gaps = build_examples(vids, embs, c_idx, loc_to_idx, reg_to_idx)
        all_rows.extend(rows)
        last_rows.append(rows[-1])
        forecast_inputs[name] = (build_forecast_input(vids, embs, c_idx, loc_to_idx, gaps),
                                 vids[-1])

        recent_sequences[name] = [{
            "title": vids[i]["title"], "country": vids[i]["country"],
            "region": vids[i]["region"],
            "gap_days": round(gaps[i], 1), "duration_min": vids[i]["duration_min"],
            "date": vids[i]["timestamp"].strftime("%Y-%m-%d"),
            "lat": round(vids[i]["lat"], 4), "lon": round(vids[i]["lon"], 4),
            "has_geo": vids[i]["has_geo"], "views": vids[i]["views"],
        } for i in range(max(0, len(vids) - CONTEXT), len(vids))]

    all_rows.sort(key=lambda r: r["date"])
    dims = (len(creator_names), len(loc_vocab), len(reg_vocab),
            [reg_to_idx.get(region_of(c), reg_to_idx["UNK"]) for c in loc_vocab])
    print(f"\nwindows: {len(all_rows)} across {len(creator_names)} creators  |  "
          f"{len(loc_vocab)} country inputs -> {len(reg_vocab)} region classes")

    # ---- rolling-origin evaluation -------------------------------------
    # Training once and extrapolating 18 months measures a harder problem
    # than the one actually run in production, where CI retrains weekly.
    # Each fold trains on everything before its origin and tests the block
    # immediately after, which is what a weekly retrain really faces.
    n = len(all_rows)
    origins = [int(n * (0.60 + 0.10 * k)) for k in range(N_FOLDS)] + [n]
    fold_metrics, fold_epochs = [], []
    print(f"\nrolling-origin evaluation ({N_FOLDS} folds, recency-weighted):")
    for k in range(N_FOLDS):
        tr_rows = all_rows[:origins[k]]
        te_rows = all_rows[origins[k]:origins[k + 1]]
        if not te_rows:
            continue
        inner_tr, inner_val = date_split(tr_rows, 0.90)
        fold_model, best_ep = fit_model(inner_tr, inner_val, dims, unk_idx,
                                        weighted=True, quiet=True)
        fold_epochs.append(best_ep)
        m = evaluate(fold_model, te_rows, unk_idx,
                     f"fold {k + 1} ({te_rows[0]['date']:%Y-%m}..{te_rows[-1]['date']:%Y-%m})")
        fold_metrics.append(m)

    def avg(key):
        vals = [m[key] for m in fold_metrics if key in m]
        return round(float(np.mean(vals)), 4) if vals else None

    rolling = {k: avg(k) for k in ("top1", "top3", "persistence_top1",
                                   "stay_auc", "move_rate", "gap_mae_days")}
    print(f"  MEAN over folds: top1={rolling['top1']} "
          f"persistence={rolling['persistence_top1']} "
          f"stay_auc={rolling['stay_auc']} gap_mae={rolling['gap_mae_days']}")
    lift = (rolling["top1"] - rolling["persistence_top1"]
            if rolling["top1"] is not None else None)
    print(f"  lift over persistence: {lift:+.4f}" if lift is not None else "")

    # ---- final model, fit on everything, for serving --------------------
    final_tr, final_val = date_split(all_rows, 0.90)
    epochs = int(np.median(fold_epochs)) if fold_epochs else 60
    print(f"\nfinal fit on all {len(all_rows)} windows "
          f"(median fold stopped at epoch {epochs}):")
    model, _ = fit_model(final_tr, final_val, dims, unk_idx, weighted=True,
                         max_epochs=max(20, epochs + 10))

    metrics = {
        "rolling_origin_mean": rolling,
        "rolling_origin_folds": fold_metrics,
        "last_video_per_channel": evaluate(model, last_rows, unk_idx, "last video/channel"),
        "train_fit": evaluate(model, final_tr, unk_idx, "train (fit check)"),
        "halflife_days": HALFLIFE_DAYS,
        "n_creators": len(creator_names),
        "n_windows": len(all_rows),
    }
    print("\nforecast: next video for each creator")
    forecasts = {}
    model.eval()
    for name in creator_names:
        if name not in forecast_inputs:
            continue
        (ci, li, si, ni), last = forecast_inputs[name]
        with torch.no_grad():
            log_p, log_gap = model(ci, li, si, ni)
        probs = log_p[0].exp()
        cur_reg = region_of(last["country"])
        cur_idx = reg_to_idx.get(cur_reg, unk_idx)
        p_stay = float(probs[cur_idx])
        order = torch.argsort(probs, descending=True)[:4].tolist()
        top = [(reg_vocab[i], round(float(probs[i]), 4)) for i in order
               if reg_vocab[i] != "UNK"][:3]
        days = float(np.expm1(float(log_gap[0])))
        eta = last["timestamp"] + pd_timedelta_days(days)
        forecasts[name] = {
            "last_video": last["title"][:80],
            "last_published": last["timestamp"].strftime("%Y-%m-%d"),
            "current_region": cur_reg,
            "p_stay": round(p_stay, 4),
            "top_regions": [{"region": r, "name": REGION_NAMES.get(r, r),
                             "prob": p} for r, p in top],
            "days_until_next": round(days, 1),
            "expected_next_upload": eta.strftime("%Y-%m-%d"),
        }
        shown = "  ".join(f"{REGION_NAMES.get(r, r)} {p:.0%}" for r, p in top)
        print(f"  {name:20} now={REGION_NAMES.get(cur_reg, cur_reg):20} "
              f"P(stay)={p_stay:.2f}  next: {shown}  "
              f"in ~{days:.0f}d ({eta:%Y-%m-%d})")

    with open(OUT_DIR / "forecasts.json", "w", encoding="utf-8") as f:
        json.dump(forecasts, f, indent=2, ensure_ascii=False)

    med = float(np.median([r["raw_gap"] for r in final_tr]))
    metrics["gap_median_baseline_mae_days"] = round(
        float(np.mean([abs(r["raw_gap"] - med) for r in all_rows[origins[0]:]])), 2)
    print(f"  median-gap baseline ({med:.1f}d): "
          f"MAE={metrics['gap_median_baseline_mae_days']}d")

    dummy = (torch.zeros(1, dtype=torch.long), torch.zeros(1, CONTEXT, dtype=torch.long),
             torch.zeros(1, CONTEXT, 384), torch.zeros(1, CONTEXT, NUM_FEATURES))
    kwargs = dict(input_names=["creator_ids", "loc_ids", "semantics", "num_feats"],
                  output_names=["loc_logits", "pred_log_gap"], opset_version=17)
    try:
        torch.onnx.export(model, dummy, str(OUT_DIR / "travel_predictor.onnx"),
                          dynamo=False, **kwargs)
    except TypeError:
        torch.onnx.export(model, dummy, str(OUT_DIR / "travel_predictor.onnx"), **kwargs)

    names = {}
    for code in loc_vocab:
        if code == "UNK":
            names[code] = "Unknown / Multi-Country"
        else:
            c = pycountry.countries.get(alpha_3=code)
            names[code] = c.name if c else code

    with open(OUT_DIR / "metadata.json", "w", encoding="utf-8") as f:
        json.dump({
            "creators": creator_names,
            "display_creators": [c for c in DISPLAY_CREATORS if c in creator_names],
            "locations": loc_vocab,
            "regions": reg_vocab,
            "region_names": {r: REGION_NAMES.get(r, r) for r in reg_vocab},
            "country_to_region": {c: region_of(c) for c in loc_vocab},
            "country_names": names,
            "centroids": {c: list(COUNTRY_CENTROIDS.get(c, (0.0, 0.0))) for c in loc_vocab},
            "window_size": CONTEXT,
            "num_features": NUM_FEATURES,
            "default_edit_lag_days": {"simon_wilson": 14, "timmy_karter": 21,
                                      "gifgas": 45, "sabbatical": 21},
            "metrics": metrics,
            "last_trained_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }, f, indent=2)

    with open(OUT_DIR / "recent_sequences.json", "w", encoding="utf-8") as f:
        json.dump(recent_sequences, f, indent=2, ensure_ascii=False)

    print("\nwrote creator-predictor/{travel_predictor.onnx,metadata.json,recent_sequences.json}")


if __name__ == "__main__":
    main()
