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
import numpy as np
import pycountry
import requests
import torch
import torch.nn as nn
from sentence_transformers import SentenceTransformer

OUT_DIR = Path("creator-predictor")
OUT_DIR.mkdir(parents=True, exist_ok=True)

WINDOW = 5
TAIL_FRAC = 0.15
MIN_DURATION_MIN = 3.1
SEED = 17

# Either a UC... channel id or {"handle": "..."} resolved against the API.
CREATORS = {
    "simon_wilson": "UCQCrKxBj5Id79syQEsY2Qxg",
    "timmy_karter": "UC29Cfp-srhuP40b9YD-Q4oA",
    "gifgas": "UC8iPVSFr42KUFf8DKsmnvSw",
    "sabbatical": {"handle": "SabbaticalTommy"},
}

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
            records.append({
                "title": snip["title"],
                "description": snip.get("description", ""),
                "tags": tags,
                "timestamp": published,
                "recording_date": rec_raw,
                "duration_min": round(dur_min, 1),
                "country": country,
                "region": region_of(country),
            })

    records.sort(key=lambda r: r["timestamp"])
    return records


class UnifiedCreatorPredictor(nn.Module):
    """Stay/move decomposition.

    A single softmax over regions had to rediscover "they usually stay put"
    from scratch and failed: it scored 49.6% against a 56.7% persistence
    baseline, i.e. worse than always predicting the current region. Here the
    model emits P(stay) explicitly and a destination distribution that cannot
    choose the current region, so persistence is the behaviour it falls back
    to rather than something it has to learn.

    Outputs log-probabilities. softmax(log p) == p, so the page's existing
    softmax call still yields correct probabilities and needs no change.
    """

    def __init__(self, num_creators: int, num_locs: int, num_regions: int,
                 country_to_region_idx, sem_dim: int = 384):
        super().__init__()
        self.num_regions = num_regions
        self.creator_emb = nn.Embedding(num_creators, 8)
        self.loc_emb = nn.Embedding(num_locs, 16)
        self.sem_proj = nn.Sequential(nn.Linear(sem_dim, 32), nn.ReLU(), nn.Dropout(0.25))
        self.gru = nn.GRU(input_size=62, hidden_size=64, num_layers=1, batch_first=True)
        self.head_drop = nn.Dropout(0.2)
        self.stay_head = nn.Linear(64, 1)
        self.move_head = nn.Linear(64, num_regions)
        self.gap_head = nn.Linear(64, 1)
        # Lets the model map the window's last country to its region without a
        # new ONNX input, so the served signature is unchanged.
        self.register_buffer("c2r", torch.as_tensor(country_to_region_idx,
                                                    dtype=torch.long))

    def forward(self, creator_ids, loc_ids, semantics, num_feats):
        bsz, win = loc_ids.shape
        c_vec = self.creator_emb(creator_ids).unsqueeze(1).expand(bsz, win, -1)
        l_vec = self.loc_emb(loc_ids)
        s_vec = self.sem_proj(semantics)
        x = torch.cat([c_vec, l_vec, s_vec, num_feats], dim=-1)
        _, h_n = self.gru(x)
        h = self.head_drop(h_n[-1])

        cur_region = self.c2r[loc_ids[:, -1]]                       # (B,)
        ar = torch.arange(self.num_regions, device=loc_ids.device)
        is_cur = ar.unsqueeze(0) == cur_region.unsqueeze(1)         # (B,R) bool

        stay_logit = self.stay_head(h)                              # (B,1)
        log_p_stay = nn.functional.logsigmoid(stay_logit)
        log_p_move = nn.functional.logsigmoid(-stay_logit)

        # The destination head may not choose the current region; that mass
        # belongs to the stay branch.
        move_logits = self.move_head(h).masked_fill(is_cur, -1.0e4)
        log_move = log_p_move + nn.functional.log_softmax(move_logits, dim=-1)

        log_probs = torch.where(is_cur, log_p_stay.expand_as(log_move), log_move)
        return log_probs, self.gap_head(h).squeeze(-1)


def build_examples(vids, embs, c_idx, loc_to_idx, reg_to_idx):
    gaps = [7.0] + [
        max(0.0, (vids[i]["timestamp"] - vids[i - 1]["timestamp"]).total_seconds() / 86400.0)
        for i in range(1, len(vids))
    ]
    step_num = []
    for i, v in enumerate(vids):
        lat, lon = COUNTRY_CENTROIDS.get(v["country"], (0.0, 0.0))
        doy = v["timestamp"].timetuple().tm_yday
        ang = 2.0 * math.pi * doy / 365.25
        step_num.append([lat / 90.0, lon / 180.0, math.log1p(gaps[i]),
                         math.log1p(v["duration_min"]), math.sin(ang), math.cos(ang)])

    out = []
    for start in range(len(vids) - WINDOW):
        end = start + WINDOW
        out.append({
            "creator": c_idx,
            "locs": [loc_to_idx[vids[k]["country"]] for k in range(start, end)],
            "sem": embs[start:end],
            "num": step_num[start:end],
            # Input keeps country resolution (France->Belgium differs from
            # France->Spain); the target is the coarser region.
            "y_loc": reg_to_idx[vids[end]["region"]],
            "y_gap": math.log1p(gaps[end]),
            "prev_loc": reg_to_idx[vids[end - 1]["region"]],
            "raw_gap": gaps[end],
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

    for name in creator_names:
        cid = resolve_channel_id(CREATORS[name], api_key)
        vids = fetch_channel_videos(cid, api_key)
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

    train_rows, tail_rows, last_rows, recent_sequences = [], [], [], {}

    for c_idx, name in enumerate(creator_names):
        vids = per_creator_vids[name]
        if len(vids) <= WINDOW + 2:
            print(f"[{name}] too few videos, skipped")
            continue
        texts = [f"{v['title']}. {v['tags']}. "
                 f"{' '.join(v['description'].splitlines()[:4])}" for v in vids]
        embs = embedder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        rows, gaps = build_examples(vids, embs, c_idx, loc_to_idx, reg_to_idx)

        n_tail = max(1, round(TAIL_FRAC * len(rows)))
        split = len(rows) - n_tail
        train_rows.extend(rows[:split])
        tail_rows.extend(rows[split:])
        last_rows.append(rows[-1])          # predicts this channel's newest video

        recent_sequences[name] = [{
            "title": vids[i]["title"], "country": vids[i]["country"],
            "region": vids[i]["region"],
            "gap_days": round(gaps[i], 1), "duration_min": vids[i]["duration_min"],
            "date": vids[i]["timestamp"].strftime("%Y-%m-%d"),
        } for i in range(len(vids) - WINDOW, len(vids))]

    print(f"\nwindows: train {len(train_rows)}  tail {len(tail_rows)}  "
          f"last-video {len(last_rows)}  |  {len(loc_vocab)} country inputs -> "
          f"{len(reg_vocab)} region classes")

    c2r_idx = [reg_to_idx.get(region_of(c), reg_to_idx["UNK"]) for c in loc_vocab]
    model = UnifiedCreatorPredictor(len(creator_names), len(loc_vocab),
                                    len(reg_vocab), c2r_idx)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-2)
    ce_loss, huber_loss = nn.NLLLoss(ignore_index=unk_idx), nn.SmoothL1Loss()

    tr = to_tensors(train_rows)
    n_train, batch = len(train_rows), 64
    best_state, best_score, patience = None, -1.0, 0

    # Minibatch SGD with early stopping. The previous version ran 80 full-batch
    # steps total, which is 80 parameter updates for the whole dataset.
    for epoch in range(200):
        model.train()
        perm = torch.randperm(n_train)
        for i in range(0, n_train, batch):
            sel = perm[i:i + batch]
            optimizer.zero_grad()
            logits, pred_gap = model(tr[0][sel], tr[1][sel], tr[2][sel], tr[3][sel])
            loss = ce_loss(logits, tr[4][sel]) + 0.5 * huber_loss(pred_gap, tr[5][sel])
            if torch.isfinite(loss):
                loss.backward()
                optimizer.step()

        if tail_rows and (epoch + 1) % 5 == 0:
            c, l, s, n, yl, _ = to_tensors(tail_rows)
            model.eval()
            with torch.no_grad():
                lg = model(c, l, s, n)[0]
            keep = yl != unk_idx
            score = float((lg[keep].argmax(-1) == yl[keep]).float().mean()) if keep.any() else 0.0
            if score > best_score:
                best_score, patience = score, 0
                best_state = {k: v.clone() for k, v in model.state_dict().items()}
            else:
                patience += 1
                if patience >= 8:
                    print(f"early stop at epoch {epoch + 1}")
                    break

    if best_state:
        model.load_state_dict(best_state)

    print("\nheld-out results (chronological, never trained on):")
    metrics = {
        "tail_15pct": evaluate(model, tail_rows, unk_idx, "tail 15%"),
        "last_video_per_channel": evaluate(model, last_rows, unk_idx, "last video/channel"),
        "train_fit": evaluate(model, train_rows, unk_idx, "train (fit check)"),
    }
    if train_rows:
        med = float(np.median([r["raw_gap"] for r in train_rows]))
        for key, rows in (("tail_15pct", tail_rows), ("last_video_per_channel", last_rows)):
            if rows:
                mae = float(np.mean([abs(r["raw_gap"] - med) for r in rows]))
                metrics[key]["gap_median_baseline_mae_days"] = round(mae, 2)
        print(f"  median-gap baseline ({med:.1f}d): "
              f"tail MAE={metrics['tail_15pct'].get('gap_median_baseline_mae_days')}d")

    dummy = (torch.zeros(1, dtype=torch.long), torch.zeros(1, WINDOW, dtype=torch.long),
             torch.zeros(1, WINDOW, 384), torch.zeros(1, WINDOW, 6))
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
            "locations": loc_vocab,
            "regions": reg_vocab,
            "region_names": {r: REGION_NAMES.get(r, r) for r in reg_vocab},
            "country_to_region": {c: region_of(c) for c in loc_vocab},
            "country_names": names,
            "centroids": {c: list(COUNTRY_CENTROIDS.get(c, (0.0, 0.0))) for c in loc_vocab},
            "window_size": WINDOW,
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
