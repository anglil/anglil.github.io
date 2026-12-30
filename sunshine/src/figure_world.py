#!/usr/bin/env python3
"""Draw the paper's world figure (Figure 1) from committed data only.

  land raster   build_fine_coconut.coastline_land(24), cached by figure_zooms
  boundary      coconut_boundary_v13.geojson.gz.b64 (outer rings and pockets)
  green tint    coconut_frac_025_v1.b64: 0.25 deg cells where half the land
                passes, the same tint the map page draws
  locations     the reference set in check_sites.py; those classified by a
                margin of 0.25 C or less are labeled, the margin computed by
                cross_validate.site_table() exactly as the build scores it

The band 40 S - 40 N is drawn in two panels on one scale, (A) 170 E - 30 W and
(B) 30 W - 170 E, so the whole figure fits a page width at a type size that
can be read in print. Splitting at 30 W runs the seam down the open Atlantic;
splitting at 170 E runs it between Vanuatu and Fiji.

Run:  python3 src/figure_world.py [out.png] [--dpi=N]
"""
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.patheffects as pe  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SUN = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from build_coconut_boundary import load_planes  # noqa: E402
from figure_zooms import SUB, SEA, LAND, GREEN, DKGREEN, ORANGE, land_raster, boundary  # noqa: E402
import cross_validate as CV  # noqa: E402

matplotlib.rcParams["font.family"] = ["Inter", "DejaVu Sans"]

LAT0, LAT1 = -40.0, 40.0
PANELS = [("A", -190.0, -30.0), ("B", -30.0, 170.0)]   # lon from -190 means 170 E
WIDTH_IN = 7.0                                         # PeerJ page width
FS_LABEL, FS_TICK, FS_LEGEND, FS_PANEL = 8.5, 8.0, 8.0, 10.5

DISPLAY = {"Florianopolis": "Florian\u00f3polis", "Laguna SC": "Laguna",
           "Medellin": "Medell\u00edn", "Brasilia": "Bras\u00edlia"}
# label offsets in points from the marker, and horizontal alignment
OFFSET = {
    "Coral Springs": (8, 7, "left"), "Medellin": (-8, 5, "right"),
    "Brasilia": (8, 5, "left"), "Florianopolis": (-8, 4, "right"),
    "Laguna SC": (-8, -8, "right"),
    "Vila do Porto": (7, 0, "left"), "Funchal": (8, 0, "left"),
    "Tenerife": (0, -11, "center"), "Alexandria": (7, 5, "left"),
    "Swakopmund": (-8, -6, "right"), "Shantou": (-7, 10, "right"),
    "Baguio": (8, 2, "left"), "Geraldton": (-8, -5, "right"),
}


def marginal_sites(limit=0.25):
    """Reference locations within `limit` C of their binding threshold."""
    out = []
    for r in CV.site_table():
        m = [r[k] - CV.PUB[k] for k in ("L1", "L2", "L3")]
        if r["WQN"] is not None:
            m.append(r["WQN"] - CV.PUB["WQN"])
        s = min(m)
        if r["gated"]:
            s = min(s, -0.5)
        if abs(s) <= limit + 1e-9:
            out.append(r)
    return out


def wrap_cols(a, per_deg, x0, x1):
    """Columns of a global lon grid (starting at -180) for [x0, x1], x0 >= -360."""
    n = a.shape[1]
    c0, c1 = int(round((x0 + 180) * per_deg)), int(round((x1 + 180) * per_deg))
    idx = np.arange(c0, c1) % n
    return a[:, idx]


def split_band(lines, shift):
    """Polylines shifted in longitude and cut where they leave the band."""
    segs = []
    for ln in lines:
        cur = []
        for x, y in ln:
            if LAT0 - 1.0 <= y <= LAT1 + 1.0:
                cur.append((x + shift, y))
            elif cur:
                if len(cur) > 1:
                    segs.append(cur)
                cur = []
        if len(cur) > 1:
            segs.append(cur)
    return segs


def lon_label(x, _pos=None):
    v = ((x + 180.0) % 360.0) - 180.0
    if abs(v) < 1e-6:
        return "0\u00b0"
    if abs(abs(v) - 180.0) < 1e-6:
        return "180\u00b0"
    return f"{abs(v):.0f}\u00b0{'E' if v > 0 else 'W'}"


def lat_label(y, _pos=None):
    if abs(y) < 1e-6:
        return "0\u00b0"
    return f"{abs(y):.0f}\u00b0{'N' if y > 0 else 'S'}"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else os.path.join(SUN, "src", "coconut_world.png")
    dpi = next((int(a.split("=", 1)[1]) for a in sys.argv[1:] if a.startswith("--dpi=")), 450)

    land = land_raster()
    r0, r1 = int((90 - LAT1) * SUB), int((90 - LAT0) * SUB)
    land = land[r0:r1]
    frac = np.asarray(load_planes(os.path.join(SUN, "coconut_frac_025_v1.b64"), 1),
                      dtype=float).reshape(720, 1440) * 10.0
    v0, v1 = int((90 - LAT1) / 0.25), int((90 - LAT0) / 0.25)
    frac = frac[v0:v1]
    outer, pock = boundary()
    sites = marginal_sites()
    assert len(sites) == 13, f"expected the 13 locations tabulated in 3.5, got {len(sites)}"

    spans = [x1 - x0 for _, x0, x1 in PANELS]
    left, right, top, gap, bottom = 0.46, 0.06, 0.26, 0.46, 0.30     # inches
    deg_in = (WIDTH_IN - left - right) / max(spans)
    ph = (LAT1 - LAT0) * deg_in
    height = top + 2 * ph + gap + bottom
    fig = plt.figure(figsize=(WIDTH_IN, height), dpi=dpi)

    halo = [pe.withStroke(linewidth=2.6, foreground="white")]
    for k, (letter, x0, x1) in enumerate(PANELS):
        w = (x1 - x0) * deg_in
        y_in = height - top - ph - k * (ph + gap)
        ax = fig.add_axes([left / WIDTH_IN, y_in / height, w / WIDTH_IN, ph / height])
        ax.set_facecolor(SEA)
        ax.imshow(wrap_cols(land, SUB, x0, x1), extent=[x0, x1, LAT0, LAT1], origin="upper",
                  cmap=matplotlib.colors.ListedColormap([SEA, LAND]), vmin=0, vmax=1,
                  interpolation="nearest", aspect="equal", zorder=1)
        f = wrap_cols(frac, 4, x0, x1)
        ax.imshow(np.ma.masked_where(f < 50.0, np.ones_like(f)), extent=[x0, x1, LAT0, LAT1],
                  origin="upper", cmap=matplotlib.colors.ListedColormap([GREEN]),
                  vmin=0, vmax=1, interpolation="nearest", aspect="equal", alpha=0.9, zorder=2)
        for shift in (0.0, -360.0):
            ax.add_collection(LineCollection(split_band(outer, shift), colors=DKGREEN,
                                             linewidths=0.55, zorder=4))
            ax.add_collection(LineCollection(split_band(pock, shift), colors=ORANGE,
                                             linewidths=0.45, zorder=5))
        for yt in (-23.44, 23.44):
            ax.axhline(yt, color="#8a99a6", lw=0.5, ls=(0, (4, 3)), zorder=3)
        ax.axhline(0.0, color="#8a99a6", lw=0.5, ls=(0, (1, 2)), zorder=3)

        for s in sites:
            lon = s["lon"] if x0 <= s["lon"] <= x1 else s["lon"] - 360.0
            if not x0 <= lon <= x1:
                continue
            inside = s["present"]
            ax.plot([lon], [s["lat"]], marker="o" if inside else "s", ms=4.6,
                    mfc=DKGREEN if inside else "white", mec=DKGREEN if inside else ORANGE,
                    mew=1.1, zorder=8)
            dx, dy, ha = OFFSET[s["name"]]
            ax.annotate(DISPLAY.get(s["name"], s["name"]), (lon, s["lat"]), xytext=(dx, dy),
                        textcoords="offset points", ha=ha, va="center", fontsize=FS_LABEL,
                        color="#15202b", zorder=9, path_effects=halo)

        ax.set_xlim(x0, x1)
        ax.set_ylim(LAT0, LAT1)
        first = int(np.ceil(x0 / 30.0)) * 30
        ax.xaxis.set_major_locator(FixedLocator(np.arange(first, x1 + 0.1, 30.0)))
        ax.yaxis.set_major_locator(FixedLocator([-40, -20, 0, 20, 40]))
        ax.xaxis.set_major_formatter(FuncFormatter(lon_label))
        ax.yaxis.set_major_formatter(FuncFormatter(lat_label))
        ax.tick_params(labelsize=FS_TICK, length=2.5, width=0.6, pad=2, colors="#2b3a46")
        for sp in ax.spines.values():
            sp.set_color("#7d8b97")
            sp.set_linewidth(0.6)
        ax.text(-0.004, 1.025, letter, transform=ax.transAxes, fontsize=FS_PANEL,
                fontweight="bold", ha="right", va="bottom", color="#15202b")

        if k == 0:
            handles = [
                Patch(facecolor=GREEN, edgecolor="none", label="Inside envelope"),
                Line2D([], [], color=DKGREEN, lw=1.2, label="Envelope boundary"),
                Line2D([], [], color=ORANGE, lw=1.0, label="Excluded pocket"),
                Line2D([], [], color="#8a99a6", lw=0.8, ls=(0, (4, 3)), label="Tropics"),
                Line2D([], [], color="none", marker="o", ms=5, mfc=DKGREEN, mec=DKGREEN,
                       label="Palms present"),
                Line2D([], [], color="none", marker="s", ms=5, mfc="white", mec=ORANGE,
                       mew=1.1, label="Palms absent"),
            ]
            fig.legend(handles=handles, loc="upper left", fontsize=FS_LEGEND, frameon=False,
                       bbox_to_anchor=((left + w + 0.06) / WIDTH_IN, (y_in + ph) / height),
                       handlelength=1.2, handletextpad=0.45, labelspacing=0.75,
                       borderaxespad=0.0, alignment="left")

    # nothing may run off the page: check every text and legend box
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    W, H = fig.bbox.width, fig.bbox.height
    for art in fig.findobj(lambda a: hasattr(a, "get_window_extent") and a.get_visible()
                           and isinstance(a, (matplotlib.text.Text, matplotlib.legend.Legend))):
        if isinstance(art, matplotlib.text.Text) and not art.get_text():
            continue
        bb = art.get_window_extent(rend)
        assert bb.x0 >= -1 and bb.y0 >= -1 and bb.x1 <= W + 1 and bb.y1 <= H + 1, \
            f"off the page: {getattr(art, 'get_text', lambda: 'legend')()!r} {bb}"
    fig.savefig(out, dpi=dpi, facecolor="white")
    print(f"wrote {out}: {WIDTH_IN:.1f} x {height:.2f} in at {dpi} dpi")
    for s in sorted(sites, key=lambda r: r["name"]):
        print(f"  {s['name']:<14} {'present' if s['present'] else 'absent '}")


if __name__ == "__main__":
    main()
