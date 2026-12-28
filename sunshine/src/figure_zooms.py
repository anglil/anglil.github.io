#!/usr/bin/env python3
"""Draw the paper's zoomed-panel figure from committed data only.

The first version of this figure was a scratch script reading three files out
of /tmp -- a land raster, the boundary rings and a table of per-site margins --
none of which was in the repository. The figure could not be redrawn from a
clone, which is the same gap check_sites.py exists to close for the site tally.
Everything here is derived from files that are committed:

  land raster   build_fine_coconut.coastline_land(24), from coastline10.b64.part*
  boundary      coconut_boundary_v13.geojson.gz.b64
  site margins  coconut_fine_sites.json for the night minimum and the pass
                fraction, the 0.25 deg planes for the coldest-month floor

Nothing is fetched. The land raster takes a while to flood-fill, so it is
cached; pass --no-cache to force a rebuild.

Panel subtitles quote margins. Those are computed here rather than typed, for
the reason check_sites.py gives: a sentence that states a number goes stale
the moment a threshold moves, and nothing catches it. A panel whose margin is
not derivable from committed data carries a note instead of a figure.

Run:  python3 src/figure_zooms.py [out.png] [--no-cache]
"""
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection, PatchCollection  # noqa: E402
from matplotlib.patches import Polygon, Patch  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from build_coconut_boundary import THRESHOLDS, l2_floor, load_planes, load_scaled  # noqa: E402

SUB = 24                       # land raster cells per degree, 2.5 arc-min
CACHE = os.path.join(SUN, "src", ".land24.npy")
SEA, LAND, GREEN, DKGREEN, ORANGE = "#eaf2f7", "#dcE1e4", "#8fd4ab", "#0b6b3a", "#b0592a"


def land_raster(use_cache=True):
    if use_cache and os.path.exists(CACHE):
        return np.load(CACHE)
    from build_fine_coconut import coastline_land
    a = coastline_land(SUB)
    try:
        np.save(CACHE, a)
    except OSError:
        pass
    return a


def boundary():
    import base64, gzip
    path = os.path.join(SUN, "coconut_boundary_v13.geojson.gz.b64")
    gj = json.loads(gzip.decompress(base64.b64decode(open(path).read())).decode())
    byname = {f["properties"].get("name"): f for f in gj["features"]}

    def rings(f):
        g = f["geometry"]
        return g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]

    outer = rings(byname["boundary_S0"])
    pock = rings(byname["boundary_S0_pockets"]) if "boundary_S0_pockets" in byname else []
    return outer, pock


def l2_margin(name):
    """Coldest-month margin as tabulated in 3.1.

    The floor slides with growing-season night warmth, so it must be evaluated
    on the night minimum the rule actually decides on -- the 30 arc-second
    wqn30 recorded per site in coconut_fine_sites.json -- not on the 0.25 deg
    plane. Taking the coarse value instead shifts the floor enough to matter at
    exactly the sites this figure is about: Tenerife reads 0.00 rather than
    0.04 and Shantou 0.17 rather than 0.19.
    """
    s = SITES[name]
    planes = load_planes(os.path.join(SUN, "coconut_temp_025_v3.b64"), 4)
    bio = load_scaled(os.path.join(SUN, "coconut_bio_025_v3.b64"), 3, 1.0)
    onland = bio[1]
    r = int(round((90.0 - s["lat"]) / 0.25 - 0.5))
    c = int(round((s["lon"] + 180.0) / 0.25 - 0.5))
    land = onland[r, c] > 0.5
    return float(planes[1][r, c] - l2_floor(np.float32(s["wqn30"]), land))


SITES = json.load(open(os.path.join(SUN, "coconut_fine_sites.json")))["sites"]


def subtitle(focus, criterion, extra=""):
    """Build the margin clause from committed data; never type the number."""
    if criterion == "wqn":
        v = SITES[focus].get("wqn30")
        if v is None:
            return extra or "margin not available from committed data"
        m = v - THRESHOLDS["WQN"]
        s = f"inside by {m:.2f} \u00b0C on the night minimum"
    elif criterion == "l2":
        s = f"inside by {l2_margin(focus):.2f} \u00b0C on the coldest-month floor"
    else:
        return extra
    return f"{s}{extra}"


PANELS = [
    ("Medell\u00edn, Antioquia", "Medellin", "wqn", " \u2014 one 2\u2032 cell, inset at 15\u00d7",
     (-77.4, -74.1, 3.0, 7.9),
     [("Medellin", "Medell\u00edn", 1, (9, 7)), ("Cali", "Cali", 1, (9, -13))]),
    ("Shantou, Guangdong", "Shantou", "l2", "", (115.4, 119.3, 22.2, 25.4),
     [("Shantou", "Shantou", 1, (9, -4)), ("Xiamen", "Xiamen", 0, (9, 4)),
      ("Hong Kong", "Hong Kong", 1, (-62, -4))]),
    ("Tenerife, Canary Islands", "Tenerife", "l2", " \u2014 the tightest margin in the set",
     (-17.5, -15.1, 27.5, 29.3),
     [("Tenerife", "Tenerife", 1, (8, 6)), ("Las Palmas", "Las Palmas", 1, (-70, 6))]),
    ("Funchal, Madeira", "Funchal", "l2", "", (-17.7, -16.1, 32.1, 33.3),
     [("Funchal", "Funchal", 1, (9, -3))]),
    ("Northern Taiwan", None, None, "the cool-wet gate: its only exclusive exclusions",
     (119.7, 122.7, 21.7, 26.0),
     [("Taipei", "Taipei", 0, (-46, -2)), ("Keelung", "Keelung", 0, (9, 5)),
      ("Yilan", "Yilan", 0, (9, -4)), ("Hualien", "Hualien", 1, (9, -2)),
      ("Taitung", "Taitung", 1, (9, -6))]),
    ("Baguio, Luzon", "Baguio", "wqn", ", at 1,540 m", (119.4, 122.1, 14.9, 17.9),
     [("Baguio", "Baguio", 1, (9, 5)), ("Manila", "Manila", 1, (9, -4))]),
]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else os.path.join(SUN, "src", "coconut_zooms.png")
    land = land_raster(use_cache="--no-cache" not in sys.argv)
    outer, pock = boundary()

    def bbox(r):
        xs = [p[0] for p in r]; ys = [p[1] for p in r]
        return min(xs), max(xs), min(ys), max(ys)
    OUT = [(r, bbox(r)) for r in outer]
    POC = [(r, bbox(r)) for r in pock]

    def hits(store, w):
        x0, x1, y0, y1 = w
        return [r for r, (a, b, c, d) in store if not (b < x0 or a > x1 or d < y0 or c > y1)]

    def draw(ax, w, lw_out=0.95, lw_poc=0.7, grid=True, adjustable="datalim"):
        x0, x1, y0, y1 = w
        r0, r1 = int((90 - y1) * SUB), int((90 - y0) * SUB)
        c0, c1 = int((x0 + 180) * SUB), int((x1 + 180) * SUB)
        ax.imshow(land[r0:r1, c0:c1], extent=[x0, x1, y0, y1], origin="upper",
                  cmap=matplotlib.colors.ListedColormap([SEA, LAND]),
                  # an all-land window normalises to a constant and would
                  # otherwise take the sea colour across the whole panel
                  vmin=0, vmax=1,
                  interpolation="nearest", aspect="auto", zorder=1)
        ax.add_collection(PatchCollection(
            [Polygon(np.array(r), closed=True) for r in hits(OUT, w)],
            facecolor=GREEN, edgecolor="none", alpha=0.85, zorder=2))
        # a pocket is land the rule excludes, so it takes the land colour
        ax.add_collection(PatchCollection(
            [Polygon(np.array(r), closed=True) for r in hits(POC, w)],
            facecolor=LAND, edgecolor="none", zorder=3))
        ax.add_collection(LineCollection([np.array(r) for r in hits(OUT, w)],
                                         colors=DKGREEN, linewidths=lw_out, zorder=4))
        ax.add_collection(LineCollection([np.array(r) for r in hits(POC, w)],
                                         colors=ORANGE, linewidths=lw_poc, zorder=5))
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
        ax.set_aspect(1.0 / np.cos(np.radians(0.5 * (y0 + y1))), adjustable=adjustable)
        if grid:
            ax.grid(True, color="#ffffff", lw=0.4, alpha=0.55, zorder=6)

    def marker(ax, s, inside, ms=6.2, mew=1.4):
        ax.plot([s["lon"]], [s["lat"]], marker="o" if inside else "s", ms=ms,
                mfc=DKGREEN if inside else "#ffffff",
                mec=DKGREEN if inside else ORANGE, mew=mew, zorder=8)

    fig, axes = plt.subplots(2, 3, figsize=(13.8, 8.6), dpi=200)
    for ax, (title, focus, crit, extra, w, sites) in zip(axes.ravel(), PANELS):
        draw(ax, w)
        for nm, lab, inside, off in sites:
            s = SITES[nm]
            marker(ax, s, inside)
            ax.annotate(lab, (s["lon"], s["lat"]), xytext=off, textcoords="offset points",
                        fontsize=8.7, color="#15202b", zorder=9,
                        bbox=dict(boxstyle="round,pad=0.14", fc="white", ec="none", alpha=0.72))
        ax.set_title(title, fontsize=10.4, color="#15202b", pad=13, loc="left")
        ax.text(0, 1.012, subtitle(focus, crit, extra), transform=ax.transAxes,
                fontsize=8.1, color="#49606f", va="bottom")
        ax.tick_params(labelsize=7.0)
        for sp in ax.spines.values():
            sp.set_color("#98a4b0"); sp.set_linewidth(0.6)

        if focus == "Medellin":
            # The admitted patch is about 9 px wide at panel scale and the
            # marker is about 17, so without an inset the dot hides the only
            # thing the panel is about.
            s = SITES["Medellin"]; h = 0.11
            iw = (s["lon"] - h, s["lon"] + h, s["lat"] - h, s["lat"] + h)
            axins = ax.inset_axes([0.60, 0.60, 0.385, 0.385])
            draw(axins, iw, lw_out=1.1, lw_poc=0.8, grid=False, adjustable="box")
            marker(axins, s, 1, ms=3.4, mew=1.0)
            axins.set_xticks([]); axins.set_yticks([])
            for sp in axins.spines.values():
                sp.set_color(DKGREEN); sp.set_linewidth(1.0)
            ax.indicate_inset_zoom(axins, edgecolor=DKGREEN, lw=0.9, alpha=0.9)

    handles = [
        Patch(facecolor=GREEN, edgecolor="none", label="Inside the envelope"),
        Patch(facecolor=LAND, edgecolor="none", label="Land outside the envelope"),
        Line2D([], [], color=DKGREEN, lw=1.5, label="Envelope boundary"),
        Line2D([], [], color=ORANGE, lw=1.1, label="Excluded pocket"),
        Line2D([], [], color="none", marker="o", mfc=DKGREEN, mec=DKGREEN, ms=6,
               label="Palms reported present"),
        Line2D([], [], color="none", marker="s", mfc="#ffffff", mec=ORANGE, mew=1.3, ms=6,
               label="Palms reported absent"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=6, fontsize=8.5, frameon=True,
               facecolor="white", edgecolor="#c3ccd3", bbox_to_anchor=(0.5, -0.004))
    fig.tight_layout(rect=[0, 0.042, 1, 1])
    dpi = next((int(a.split("=", 1)[1]) for a in sys.argv[1:]
                if a.startswith("--dpi=")), None)
    fig.savefig(out, bbox_inches="tight", facecolor="white",
                **({"dpi": dpi} if dpi else {}))
    print(f"wrote {out}" + (f" at {dpi} dpi" if dpi else ""))
    for _, focus, crit, extra, _, _ in PANELS:
        if focus:
            print(f"  {focus:<10} {subtitle(focus, crit, extra)}")


if __name__ == "__main__":
    main()
