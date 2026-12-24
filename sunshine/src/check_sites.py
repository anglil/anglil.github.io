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
    ("Haikou", 20.04, 110.32), ("Zhanjiang", 21.27, 110.36), ("Beihai", 21.48, 109.12),
    ("Hong Kong", 22.32, 114.17), ("Shantou", 23.35, 116.68),
    ("Jinghong", 22.00, 100.80), ("Yonaguni", 24.45, 123.00),
    ("Hualien", 23.98, 121.60), ("Taitung", 22.76, 121.14),
    # isolated specimens persist in the city; its urban heat island offsets a
    # coldest month that would otherwise be marginal
    ("Taipei", 25.03, 121.57),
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
    # Keelung and Yilan are reported as not supporting survival. Both read
    # WARMER than Taipei at 30 arc-sec (24.5 and 24.4 against 24.2), and
    # Taipei and Keelung share one 0.25 deg cell so their coldest month is
    # identical, so no monotone thermal rule separates them from Taipei.
    # They stay here as recorded misses rather than being fitted away.
    ("Keelung", 25.13, 121.74), ("Yilan", 24.757, 121.753),
    ("Baguio", 16.41, 120.59),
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
    fine = {"sites": fine}
    moved = [n for n, d in fine["sites"].items()
             if d.get("snapped_km", 0) > 0.0]
    if moved:
        print(f"\n  {len(moved)} site(s) snapped to the nearest land cell: "
              + ", ".join(f"{n} {fine['sites'][n]['snapped_km']}km" for n in sorted(moved)))


if __name__ == "__main__":
    main()
