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

Layout: six panels, three across, on a 7-inch page width with 8-point type,
the size at which PeerJ asks figure text to be readable in print.

Run:  python3 src/figure_zooms.py [out.png] [--no-cache] [--dpi=N]
"""
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.patheffects  # noqa: E402,F401
from matplotlib.collections import LineCollection, PatchCollection  # noqa: E402
from matplotlib.patches import Polygon, Patch  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from build_coconut_boundary import THRESHOLDS, l2_floor, load_planes, load_scaled  # noqa: E402

SUB = 24                       # land raster cells per degree, 2.5 arc-min
CACHE = os.path.join(SUN, "src", ".land24.npy")
SEA, LAND, GREEN, DKGREEN, ORANGE = "#eaf2f7", "#dcE1e4", "#8fd4ab", "#0b6b3a", "#b0592a"
WIDTH_IN = 7.0                                   # PeerJ page width
FS_TITLE, FS_TEXT = 9.0, 8.0                     # titles; everything else
matplotlib.rcParams["font.family"] = ["Inter", "DejaVu Sans"]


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


MEASURED = {}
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
    ("Medell\u00edn, Antioquia", "Medellin", "wqn", "; a {patch} patch, inset {mag}",
     (-77.4, -74.1, 3.0, 7.9),
     [("Medellin", "Medell\u00edn", 1, (-8, -9)), ("Cali", "Cali", 1, (8, 2))]),
    ("Shantou, Guangdong", "Shantou", "l2", "", (115.4, 119.3, 22.2, 25.4),
     [("Shantou", "Shantou", 1, (9, -4)), ("Xiamen", "Xiamen", 0, (9, 4)),
      ("Hong Kong", "Hong Kong", 1, (-62, -4))]),
    ("Tenerife, Canary Islands", "Tenerife", "l2", "",
     (-17.5, -15.1, 27.5, 29.3),
     [("Tenerife", "Tenerife", 1, (8, 6)), ("Las Palmas", "Las Palmas", 1, (-8, 10))]),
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


def lon_fmt(x, _pos=None):
    v = round(x, 2)
    return "0\u00b0" if v == 0 else f"{abs(v):g}\u00b0{'E' if v > 0 else 'W'}"


def lat_fmt(y, _pos=None):
    v = round(y, 2)
    return "0\u00b0" if v == 0 else f"{abs(v):g}\u00b0{'N' if v > 0 else 'S'}"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else os.path.join(SUN, "src", "coconut_zooms.png")
    dpi = next((int(a.split("=", 1)[1]) for a in sys.argv[1:] if a.startswith("--dpi=")), 450)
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

    def draw(ax, w, lw_out=0.8, lw_poc=0.6, grid=True, adjustable="datalim"):
        x0, x1, y0, y1 = w
        # The axes box is fixed, so the view widens beyond `w` along one axis
        # to keep the map's aspect. Draw everything over a padded window so
        # the widened view is filled with map, not left blank.
        pad = max(x1 - x0, y1 - y0)
        px0, px1, py0, py1 = x0 - pad, x1 + pad, max(-90.0, y0 - pad), min(90.0, y1 + pad)
        r0, r1 = int((90 - py1) * SUB), int((90 - py0) * SUB)
        c0, c1 = int((px0 + 180) * SUB), int((px1 + 180) * SUB)
        ax.set_facecolor(SEA)
        ax.imshow(land[r0:r1, c0:c1],
                  extent=[c0 / SUB - 180, c1 / SUB - 180, 90 - r1 / SUB, 90 - r0 / SUB],
                  origin="upper", cmap=matplotlib.colors.ListedColormap([SEA, LAND]),
                  # an all-land window normalises to a constant and would
                  # otherwise take the sea colour across the whole panel
                  vmin=0, vmax=1, interpolation="nearest", aspect="auto", zorder=1)
        wp = (px0, px1, py0, py1)
        ax.add_collection(PatchCollection(
            [Polygon(np.array(r), closed=True) for r in hits(OUT, wp)],
            facecolor=GREEN, edgecolor="none", alpha=0.85, zorder=2))
        # a pocket is land the rule excludes, so it takes the land colour
        ax.add_collection(PatchCollection(
            [Polygon(np.array(r), closed=True) for r in hits(POC, wp)],
            facecolor=LAND, edgecolor="none", zorder=3))
        ax.add_collection(LineCollection([np.array(r) for r in hits(OUT, wp)],
                                         colors=DKGREEN, linewidths=lw_out, zorder=4))
        ax.add_collection(LineCollection([np.array(r) for r in hits(POC, wp)],
                                         colors=ORANGE, linewidths=lw_poc, zorder=5))
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
        ax.set_aspect(1.0 / np.cos(np.radians(0.5 * (y0 + y1))), adjustable=adjustable)
        if grid:
            ax.grid(True, color="#ffffff", lw=0.4, alpha=0.55, zorder=6)

    def marker(ax, s, inside, ms=4.8, mew=1.1):
        ax.plot([s["lon"]], [s["lat"]], marker="o" if inside else "s", ms=ms,
                mfc=DKGREEN if inside else "#ffffff",
                mec=DKGREEN if inside else ORANGE, mew=mew, zorder=8)

    # layout, in inches: three square panels across, two rows
    left, right, colgap = 0.44, 0.04, 0.46
    side = (WIDTH_IN - left - right - 2 * colgap) / 3
    title_blk, tick_blk, legend_blk = 0.56, 0.26, 0.42
    row = title_blk + side + tick_blk
    height = 2 * row + legend_blk
    fig = plt.figure(figsize=(WIDTH_IN, height), dpi=dpi)
    halo = [matplotlib.patheffects.withStroke(linewidth=2.4, foreground="white")]
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    fprop = FontProperties(family=matplotlib.rcParams["font.family"])

    def wrap(text, width_pt):
        """Greedy wrap by measured width, so no line runs past the panel."""
        lines, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if cur and TextPath((0, 0), trial, size=FS_TEXT, prop=fprop).get_extents().width > width_pt:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        return lines + ([cur] if cur else [])

    subs, insets = {}, {}
    for k, (title, focus, crit, extra, w, sites) in enumerate(PANELS):
        rr, cc = divmod(k, 3)
        x_in = left + cc * (side + colgap)
        y_in = height - (rr + 1) * row + tick_blk
        ax = fig.add_axes([x_in / WIDTH_IN, y_in / height, side / WIDTH_IN, side / height])
        draw(ax, w)
        for nm, lab, inside, off in sites:
            s = SITES[nm]
            marker(ax, s, inside)
            ax.annotate(lab, (s["lon"], s["lat"]), xytext=off, textcoords="offset points",
                        fontsize=FS_TEXT, color="#15202b", zorder=9, va="center",
                        ha="right" if off[0] < 0 else ("center" if off[0] == 0 else "left"),
                        path_effects=halo,
                        # a label set well away from its marker gets a leader
                        arrowprops=(dict(arrowstyle="-", lw=0.5, color="#5b6b77",
                                         shrinkA=1, shrinkB=3.5)
                                    if abs(off[0]) >= 20 else None))
        sub = wrap(subtitle(focus, crit, extra.format(patch="2\u2032", mag="15\u00d7")), side * 72 - 2)
        assert len(sub) <= 2, f"subtitle needs {len(sub)} lines: {sub}"
        subs[focus] = (ax, extra, crit, ax.annotate("\n".join(sub), (0, 1), xycoords="axes fraction", xytext=(0, 3),
                    textcoords="offset points", fontsize=FS_TEXT, color="#49606f",
                    va="bottom", ha="left", linespacing=1.15))
        lift = 3 + len(sub) * FS_TEXT * 1.15 * 1.18 + 2
        ax.annotate("ABCDEF"[k], (0, 1), xycoords="axes fraction", xytext=(0, lift),
                    textcoords="offset points", fontsize=FS_TITLE, fontweight="bold",
                    color="#15202b", va="bottom", ha="left")
        ax.annotate(title, (0, 1), xycoords="axes fraction", xytext=(11, lift),
                    textcoords="offset points", fontsize=FS_TITLE, color="#15202b",
                    va="bottom", ha="left")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=3, steps=[1, 2, 2.5, 5, 10]))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
        ax.xaxis.set_major_formatter(FuncFormatter(lon_fmt))
        ax.yaxis.set_major_formatter(FuncFormatter(lat_fmt))
        ax.tick_params(labelsize=FS_TEXT, length=2.5, width=0.6, pad=2, colors="#2b3a46")
        for sp in ax.spines.values():
            sp.set_color("#98a4b0"); sp.set_linewidth(0.6)

        if focus == "Medellin":
            # The admitted patch is a few pixels wide at panel scale and the
            # marker is wider, so without an inset the dot hides the only
            # thing the panel is about.
            s = SITES["Medellin"]; h = 0.11
            iw = (s["lon"] - h, s["lon"] + h, s["lat"] - h, s["lat"] + h)
            axins = ax.inset_axes([0.58, 0.58, 0.40, 0.40])
            draw(axins, iw, lw_out=0.9, lw_poc=0.7, grid=False, adjustable="box")
            marker(axins, s, 1, ms=3.0, mew=0.9)
            axins.set_xticks([]); axins.set_yticks([])
            for sp in axins.spines.values():
                sp.set_color(DKGREEN); sp.set_linewidth(0.9)
            ax.indicate_inset_zoom(axins, edgecolor=DKGREEN, lw=0.8, alpha=0.9)
            insets[focus] = axins

    handles = [
        Patch(facecolor=GREEN, edgecolor="none", label="Inside the envelope"),
        Patch(facecolor=LAND, edgecolor="none", label="Land outside the envelope"),
        Line2D([], [], color=DKGREEN, lw=1.3, label="Envelope boundary"),
        Line2D([], [], color=ORANGE, lw=1.0, label="Excluded pocket"),
        Line2D([], [], color="none", marker="o", mfc=DKGREEN, mec=DKGREEN, ms=5,
               label="Palms reported present"),
        Line2D([], [], color="none", marker="s", mfc="#ffffff", mec=ORANGE, mew=1.1, ms=5,
               label="Palms reported absent"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, fontsize=FS_TEXT, frameon=False,
               bbox_to_anchor=(0.5, 0.004), columnspacing=1.6, handlelength=1.5,
               handletextpad=0.5, labelspacing=0.5)

    # The Medellin subtitle states the size of the admitted patch and the
    # inset's magnification; both are measured, from the boundary and from
    # the axes as drawn, rather than typed.
    fig.canvas.draw()
    from matplotlib.path import Path as MPath
    for focus, axins in insets.items():
        ax, extra, crit, ann = subs[focus]
        s = SITES[focus]
        ring = next(r for r in outer if MPath(r).contains_point((s["lon"], s["lat"])))
        span = 60 * max(max(p[0] for p in ring) - min(p[0] for p in ring),
                        max(p[1] for p in ring) - min(p[1] for p in ring))
        per_px = lambda a: (a.get_xlim()[1] - a.get_xlim()[0]) / a.get_window_extent().width
        mag = per_px(ax) / per_px(axins)
        text = subtitle(focus, crit, extra.format(patch=f"{span:.0f}\u2032",
                                                   mag=f"{mag:.0f}\u00d7"))
        sub = wrap(text, side * 72 - 2)
        assert len(sub) <= 2, f"subtitle needs {len(sub)} lines: {sub}"
        ann.set_text("\n".join(sub))
        MEASURED[focus] = (span, mag)

    # nothing may run off the page or into a neighbouring panel's title
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    W, H = fig.bbox.width, fig.bbox.height
    arts = list(fig.legends)
    for ax in fig.axes:
        arts += [t for t in ax.texts if t.get_text()]
        for axis, (lo, hi) in ((ax.xaxis, ax.get_xlim()), (ax.yaxis, ax.get_ylim())):
            arts += [lab for loc, lab in zip(axis.get_ticklocs(), axis.get_ticklabels())
                     if lo <= loc <= hi and lab.get_text()]
    for art in arts:
        bb = art.get_window_extent(rend)
        assert bb.x0 >= -1 and bb.y0 >= -1 and bb.x1 <= W + 1 and bb.y1 <= H + 1, \
            f"off the page: {getattr(art, 'get_text', lambda: 'legend')()!r}"
    fig.savefig(out, dpi=dpi, facecolor="white")
    print(f"wrote {out}: {WIDTH_IN:.1f} x {height:.2f} in at {dpi} dpi")
    for _, focus, crit, extra, _, _ in PANELS:
        if focus:
            span, mag = MEASURED.get(focus, (None, None))
            ex = extra.format(patch=f"{span:.0f}\u2032", mag=f"{mag:.0f}\u00d7") if span else extra
            print(f"  {focus:<10} {subtitle(focus, crit, ex)}")

if __name__ == "__main__":
    main()
