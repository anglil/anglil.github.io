#!/usr/bin/env python3
"""Score the published coconut rule against a named list of field-checked sites.

The page states a tally ("on N check sites the rule is X/N"). That sentence
went stale once before, when the freeze floor moved from 3.5 to 1.2 and Tampa
and Brisbane changed hands without the prose being touched. This script exists
so the tally is recomputed from the shipped data files rather than remembered.

Ground truth is field reports collected from palmtalk.org, not a published
range map. A site is listed only where those reports are explicit about
whether established coconut palms persist there. Sites whose status is
genuinely unsettled are left out rather than guessed at.

Run from anywhere:  python3 src/check_sites.py
Exit status is 0 whatever the score; the point is the printed report.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

from build_coconut_boundary import load_planes, load_scaled, margin_field, THRESHOLDS

# (name, lat, lon). Coconut palms established and persisting.
COCONUT = [
    # Cordillera hill station at 1,540 m, a self-sustaining stand and
    # about as high as the palm survives anywhere. This map's standard is
    # bare survival, not yield: the usual 600 m "limit", and the thin
    # endosperm reported above 500 m, are fruiting and oil criteria, which
    # the rule deliberately leaves out along with water.
    ("Baguio", 16.41, 120.59),
    ("Haikou", 20.04, 110.32), ("Zhanjiang", 21.27, 110.36), ("Beihai", 21.48, 109.12),
    ("Hong Kong", 22.32, 114.17), ("Shantou", 23.35, 116.68),
    ("Jinghong", 22.00, 100.80), ("Yonaguni", 24.45, 123.00),
    ("Hualien", 23.98, 121.60), ("Taitung", 22.76, 121.14),

    ("Chennai", 13.08, 80.27), ("Kochi", 9.93, 76.27), ("Mumbai", 19.08, 72.88),
    ("Colombo", 6.93, 79.86), ("Yangon", 16.87, 96.20), ("Manila", 14.60, 120.98),
    ("Jakarta", -6.21, 106.85), ("Singapore", 1.35, 103.82),
    ("Miami", 25.76, -80.19), ("Fort Lauderdale", 26.12, -80.14),
    ("Coral Springs", 26.27, -80.27), ("Stuart FL", 27.20, -80.25),
    ("Naples FL", 26.14, -81.79), ("Key West", 24.56, -81.78), ("Tampa", 27.95, -82.46),
    ("Havana", 23.11, -82.37), ("Honolulu", 21.31, -157.86),
    ("Merida", 20.97, -89.62), ("La Paz BCS", 24.14, -110.31), ("Culiacan", 24.81, -107.39),
    ("Cali", 3.44, -76.52), ("Medellin", 6.24, -75.58),
    ("Lima", -12.05, -77.04), ("Trujillo", -8.11, -79.03),
    ("Piura", -5.19, -80.63), ("Rio de Janeiro", -22.91, -43.17),
    ("Brasilia", -15.79, -47.88), ("Florianopolis", -27.60, -48.55),
    ("Laguna SC", -28.48, -48.78),
    ("Funchal", 32.65, -16.91), ("Las Palmas", 28.12, -15.43), ("Lanzarote", 28.96, -13.55),
    # -16.25 sits exactly on a cell edge, where the verdict flips on
    # rounding convention alone; use the real coordinate.
    ("Tenerife", 28.4682, -16.2546), ("Bermuda", 32.31, -64.78),
    ("Lagos", 6.52, 3.38), ("Luanda", -8.84, 13.23), ("Namibe", -15.19, 12.15),
    # mid-Atlantic islands. Saint Helena is absent from WorldClim's grid
    # entirely, so it is judged on the reanalysis criteria alone.
    ("Saint Helena", -15.955, -5.718), ("Ascension", -7.93, -14.42),
    ("Durban", -29.86, 31.02), ("Toliara", -23.35, 43.67),
    ("Darwin", -12.46, 130.84), ("Cairns", -16.92, 145.77),
    ("Townsville", -19.26, 146.82), ("Geraldton", -28.77, 114.61),
    ("Brisbane", -27.47, 153.03),
]

# (name, lat, lon). No established coconut palms; the reason is the rule's job.
NON_COCONUT = [
    ("Sydney", -33.87, 151.21), ("Perth", -31.95, 115.86),
    ("Corpus Christi", 27.80, -97.40), ("Brownsville", 25.90, -97.50),
    # Tended urban specimens only, not a self-sustaining population.
    ("Matamoros", 25.88, -97.50),
    ("Mexicali", 32.65, -115.47), ("Orlando", 28.54, -81.38),
    ("San Diego", 32.72, -117.16), ("Los Angeles", 34.05, -118.24),
    ("Xiamen", 24.48, 118.09), ("Kunming", 25.04, 102.72), ("Dalat", 11.94, 108.44),
    # Northern Taiwan. The standard is unassisted survival: what persists in
    # Taipei is human-tended, as in Matamoros, so all three are excluded.
    ("Taipei", 25.03, 121.57), ("Keelung", 25.13, 121.74),
    ("Yilan", 24.757, 121.753),
    ("Cape Town", -33.92, 18.42), ("Walvis Bay", -22.96, 14.51),
    ("Swakopmund", -22.68, 14.53), ("Luderitz", -26.65, 15.16),
    ("Antofagasta", -23.65, -70.40), ("Iquique", -20.21, -70.15),
    ("Curitiba", -25.43, -49.27), ("Porto Alegre", -30.03, -51.23),
    ("Montevideo", -34.90, -56.16), ("Buenos Aires", -34.60, -58.38),
    ("Nairobi", -1.29, 36.82), ("Addis Ababa", 9.03, 38.74),
    ("Mexico City", 19.43, -99.13), ("Bogota", 4.71, -74.07),
    ("Malta", 35.90, 14.51), ("Lisbon", 38.72, -9.14), ("Agadir", 30.43, -9.60),
    ("Alexandria", 31.20, 29.92), ("Vila do Porto", 36.94, -25.14),
    ("Ponta Delgada", 37.74, -25.68),
]


def main():
    sun = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    planes = load_planes(os.path.join(sun, "coconut_temp_025_v3.b64"), 4)
    # as in build_coconut_boundary.main: planes 0 and 2 are tenths of degC,
    # plane 1 is a 0/1 land mask and must not be scaled.
    bio = load_scaled(os.path.join(sun, "coconut_bio_025_v3.b64"), 3, 1.0)
    bio = np.stack([bio[0] / 10.0, bio[1], bio[2] / 10.0])
    S = margin_field(planes, bio)
    land = bio[1] > 0.5

    def verdict(lat, lon):
        r = int(round((90.0 - lat) / 0.25 - 0.5))
        c = int(round((lon + 180.0) / 0.25 - 0.5))
        return float(S[r, c]), bool(land[r, c])

    print(f"thresholds {THRESHOLDS}\n")
    misses = []
    for label, sites, want in (("coconut", COCONUT, True), ("non-coconut", NON_COCONUT, False)):
        hit = 0
        for name, lat, lon in sites:
            s, on_land = verdict(lat, lon)
            got = s >= 0.0 and on_land
            if got == want:
                hit += 1
            else:
                misses.append((name, want, s))
        print(f"{label:12s} {hit}/{len(sites)}")

    total = len(COCONUT) + len(NON_COCONUT)
    print(f"\noverall      {total - len(misses)}/{total}")
    if misses:
        print("\nmisses:")
        for name, want, s in misses:
            print(f"  {name:16s} should be {'in ' if want else 'out'}  S={s:+.2f}")

    # The line the page draws is decided on the 30 arc-second grid, which is
    # far too large to ship, so the scores above are the 0.25 deg rule only.
    # The authoritative verdicts come from the build and are committed with
    # the products; report them here so the two cannot quietly disagree.
    fine_path = os.path.join(sun, "coconut_fine_sites.json")
    if not os.path.exists(fine_path):
        print("\n(no coconut_fine_sites.json; run src/build_fine_coconut.py)")
        return
    import json
    fine = json.load(open(fine_path))["sites"]
    # The build records what the rule DID; the truth lists above are the
    # truth. Join them here rather than trusting the summary the build
    # stored, so relabelling a site does not need a 40-minute rebuild.
    seen, hit_co, hit_nc, bad = 0, 0, 0, []
    for label, group, want in (("coconut", COCONUT, True),
                               ("non-coconut", NON_COCONUT, False)):
        for name, _, _ in group:
            d = fine.get(name)
            if d is None:
                continue
            seen += 1
            if d["got"] == want:
                if want:
                    hit_co += 1
                else:
                    hit_nc += 1
            else:
                bad.append((name, want, d))
    print(f"\n30 arc-second grid (what the drawn line uses)")
    print(f"  coconut      {hit_co}/{sum(1 for n, _, _ in COCONUT if n in fine)}")
    print(f"  non-coconut  {hit_nc}/{sum(1 for n, _, _ in NON_COCONUT if n in fine)}")
    print(f"  overall      {hit_co + hit_nc}/{seen}")
    if bad:
        print("\n  misses:")
        for name, want, d in sorted(bad):
            print(f"    {name:16s} should be {'in ' if want else 'out'} "
                  f" S30={d.get('S30', float('nan')):+.2f}"
                  f"  night min {d.get('wqn30', float('nan')):.1f}")
    # The build embeds its own summary in coconut_fine_sites.json. Relabelling
    # a site here needs no rebuild -- the verdicts above are recomputed from
    # the lists in this file -- so that embedded block goes stale the moment
    # ground truth changes, and anyone reading the JSON would see the old
    # score. Say so rather than let two numbers sit side by side.
    emb = json.load(open(fine_path)).get("summary") or {}
    if emb and emb.get("correct") != hit_co + hit_nc:
        print(f"\n  note: coconut_fine_sites.json still carries the build's own "
              f"summary, {emb.get('correct')}/{emb.get('total')} "
              f"misses {emb.get('misses')}. Ground truth has moved since that "
              f"build; the tally above is authoritative and CI will refresh the "
              f"file on the next run.")
    score_drawn_line(fine)
    check_pass_fractions(fine)
    fine = {"sites": fine}
    moved = [n for n, d in fine["sites"].items()
             if d.get("snapped_km", 0) > 0.0]
    if moved:
        print(f"\n  {len(moved)} site(s) snapped to the nearest land cell: "
              + ", ".join(f"{n} {fine['sites'][n]['snapped_km']}km" for n in sorted(moved)))


def score_drawn_line(fine_sites):
    """Score the polygon the map actually draws, not the per-site probe.

    These are different questions and they gave different answers: the probe
    asks whether a site's own 30-arc-second cell passes, while the line is
    contoured where half of a 0.25 deg cell's LAND passes. A narrow valley
    floor can clear the rule while its cell stays far below half, so the
    site tally read 90/91 with Medellin "in" for a release while the line
    on screen ran outside the city. Nothing compared the two, so the page
    claimed a site the map excluded. This compares them.
    """
    import base64, gzip, json
    sun = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(sun, "coconut_boundary_v13.geojson.gz.b64")
    if not os.path.exists(path):
        print("\n  (no boundary file on disk; skipping the drawn-line score)")
        return 0
    gj = json.loads(gzip.decompress(base64.b64decode(open(path).read())).decode())
    byname = {f["properties"].get("name"): f for f in gj["features"]}

    def rings(f):
        g = f["geometry"]
        return g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]

    def crosses(x, y, ring):
        c = False
        n = len(ring)
        for a in range(n):
            x1, y1 = ring[a][:2]
            x2, y2 = ring[(a + 1) % n][:2]
            if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-18) + x1):
                c = not c
        return c

    outer = rings(byname["boundary_S0"])
    pock = rings(byname.get("boundary_S0_pockets", byname["boundary_S0"])) \
        if "boundary_S0_pockets" in byname else []
    truth = {n: True for n, _, _ in COCONUT}
    truth.update({n: False for n, _, _ in NON_COCONUT})
    split, wrong = [], []
    for name, d in fine_sites.items():
        want = truth.get(name)
        if want is None:
            continue
        x, y = d["lon"], d["lat"]
        inside = (sum(crosses(x, y, r) for r in outer) % 2 == 1) and \
                 (sum(crosses(x, y, r) for r in pock) % 2 == 0)
        if inside != want:
            wrong.append((name, want, inside, d.get("got")))
        if inside != bool(d.get("got")):
            split.append((name, bool(d.get("got")), inside))
    n = len(wrong)
    print(f"\nDrawn line (point-in-polygon against the published boundary)")
    print(f"  overall      {len(truth) - n}/{len(truth)}")
    for name, want, got, probe in sorted(wrong):
        print(f"    {name:16s} should be {'in ' if want else 'out'} "
              f" line says {'in ' if got else 'out'}"
              f"  probe says {'in' if probe else 'out'}")
    if split:
        print(f"\n  {len(split)} site(s) where the line and the per-site probe disagree:")
        for name, probe, line in sorted(split):
            print(f"    {name:16s} probe {'in ' if probe else 'out'} "
                  f" line {'in ' if line else 'out'}"
                  f"   (the page must not claim the probe's verdict for the map)")
    return n


def check_pass_fractions(fine_sites):
    """Cross-check each site's stored pass fraction against the shipped layer.

    Both are meant to be one quantity, the share of a site's 0.25 deg cell
    whose land clears the conjunction, but they come from different places:
    cell_pass_fraction is written into coconut_fine_sites.json by a build,
    while coconut_frac_025_v1.b64 is the layer the page shades. A build that
    is not rerun after a threshold moves leaves the two disagreeing and
    nothing noticed. Ten sites were out by more than 0.02 before this check
    existed, the worst by 0.69 -- Cali read 1.00 in the JSON against 0.31 in
    the layer, Medellin 0.28 against 0.00 -- and a paragraph of the paper was
    written off the wrong one.

    Where they differ, believe the layer: it is what the page draws, and it
    is what the published boundary says. Sampling each cell's land against
    that boundary tracks the layer to within 0.07 at every disagreeing site
    and misses the JSON by as much as 0.7. The fix is to rerun
    build_fine_coconut.py, never to hand-edit either file.
    """
    sun = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(sun, "coconut_frac_025_v1.b64")
    if not os.path.exists(path):
        print("\n(no coconut_frac_025_v1.b64; skipping the pass-fraction check)")
        return 0
    frac = load_scaled(path, 1, 1.0)[0] / 100.0
    bad, seen = [], 0
    for name, d in fine_sites.items():
        got = d.get("cell_pass_fraction")
        if got is None:
            continue
        seen += 1
        r = int(round((90.0 - d["lat"]) / 0.25 - 0.5))
        c = int(round((d["lon"] + 180.0) / 0.25 - 0.5))
        want = float(frac[r, c])
        if abs(want - got) > 0.02:
            bad.append((abs(want - got), name, got, want))
    print("\nPass fraction: coconut_fine_sites.json against coconut_frac_025_v1")
    if not bad:
        print(f"  all {seen} sites agree within 0.02")
        return 0
    bad.sort(reverse=True)
    print(f"  {len(bad)} of {seen} sites disagree by more than 0.02. The layer is "
          f"the one the page draws and the one the boundary agrees with, so the "
          f"stored values are stale:")
    for _, name, got, want in bad[:12]:
        print(f"    {name:16s} json {got:5.2f}   layer {want:5.2f}")
    if len(bad) > 12:
        print(f"    ... and {len(bad) - 12} more")
    print("  rerun src/build_fine_coconut.py to regenerate coconut_fine_sites.json; "
          "do not quote cell_pass_fraction from it until you have.")
    return len(bad)


if __name__ == "__main__":
    main()
