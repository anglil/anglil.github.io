# Bay Area Sunshine Map

Pixel-level sunshine for the nine Bay Area counties (Alameda, Contra Costa,
Marin, Napa, San Francisco, San Mateo, Santa Clara, Solano, Sonoma),
published at https://anglil.github.io/sunshine/ with a tab in the homepage
left sidebar.

## Data

- **Source:** NREL National Solar Radiation Database (NSRDB), Physical Solar
  Model v4, GOES CONUS product — satellite-derived irradiance at
  **2 km spatial / 5-minute temporal** resolution, accessed via NREL's HSDS
  service (`/nrel/nsrdb/GOES/conus/v4.0.0/nsrdb_conus_<year>.h5`).
- **Years:** 2019–2025 (7 complete years), averaged into a monthly
  climatology.
- **Pixels:** 4,733 NSRDB grid cells whose centers fall inside the nine
  county polygons.
- **Sunshine hours:** time with direct normal irradiance (DNI) > 120 W/m²,
  the WMO sunshine-duration definition, sampled every 30 minutes from the 5-minute data
  (each sample weighted 0.5 h; validated to <1% of full-resolution
  sunshine fraction on test pixels).
  Reported per calendar month and per year (mean over 2019–2025).
- **GHI:** global horizontal irradiance, mean daily total in kWh/m²/day,
  per month and per year.
- Month assignment uses local time approximated as UTC−8 (no DST shift);
  this moves at most a few hours across month boundaries.

## Files

- `index.html` — interactive map (Leaflet + canvas pixel layer, month and
  metric toggles, hover readout). Deployed to `sunshine/` in the
  anglil.github.io repo together with `data.json` and `counties.geojson`.
- `data.json` — per-pixel annual + monthly sunshine hours and GHI.
- `pixels.csv` — same data as a flat table.
- `aggregate2.py` — pulls NSRDB via HSDS and aggregates per year
  (checkpoints `agg_<year>.npz`).
- `finalize.py` — combines checkpoints into `data.json`, `pixels.csv`,
  `stats.json`.
- `stats.json` — named-place values, county means, extremes.

## Caveats

- NSRDB is a satellite/model product, not ground measurement; 2 km cells
  smooth hyperlocal effects (a single fog bank edge, terrain shading).
- "Sunshine hours" by the DNI > 120 W/m² rule is not identical to
  station-reported sunshine (Campbell–Stokes / ASOS), but is the standard
  satellite-era definition and is comparable across pixels.
- The map is a static climatology (2019–2025 average) served from GitHub
  Pages; it does not show live weather.

## Live overlay (added 2026-12-18)

- NOAA nowCOAST WMS (keyless, CORS `*`, verified returning Bay Area tiles):
  GOES `goes_visible_imagery` (day), `goes_shortwave_imagery` (shortwave-IR
  fog product, night; Auto mode switches by Pacific hour), and MRMS
  `conus_base_reflectivity_mosaic` radar. 5-minute imagery cadence;
  page re-checks every 5 minutes, shows image time + age, opacity slider,
  graceful notice on tile/source failure. No backend or API key.
- Limitations: visible is dark at night; shortwave-IR fog contrast is best
  after dark and weaker by day; imagery typically a few minutes old.

## Strict clear-sky update (2026-12-19)

Angli questioned fidelity vs Wikipedia city climate sunshine (SF ~3,000 h/yr)
and asked for a strict definition: any cloud in the pixel disqualifies the
sample. Recomputed from the same NSRDB PSM v4 dataset, same 4,733 2-km
pixels, 2019-2025, 30-min sampling weighted 0.5 h
(`aggregate_strict.py` -> `strict_<year>.npz`, `finalize_strict.py`):

- **Strict clear-sky (new default):** `cloud_type == 0` (Clear) and solar
  zenith < 90 deg. Codes: 0 Clear, 1 Probably Clear, 2 Fog, 3 Water,
  4 Super-Cooled Water, 5 Mixed, 6 Opaque Ice, 7 Cirrus, 8 Overlapping,
  9 Overshooting, 10 Unknown, 11 Dust, 12 Smoke, -15 N/A.
- **Clear + probably clear:** `cloud_type <= 1`, zenith < 90 deg.
- **WMO sunshine (previous default, retained):** DNI > 120 W/m2.
- GHI retained. Hover shows h/yr, h/day, and selected-month h and h/day.

Why wiki differs: SF Wikipedia sunshine 3,061.7 h/yr is NOAA sun data
1961-1974 for downtown (not 1991-2020; that period is temp/precip normals),
a point bright-sunshine record. San Jose wiki: 3,096.7 h/yr, NOAA source,
period not stated in table. Oakland/Santa Rosa/Napa wiki climate tables
have no sunshine row. Comparison (2019-2025 pixel at place):
SF Downtown wiki 3,062 vs WMO 3,347 (+9%), clear+probably 2,966 (-3%),
strict 2,377 (-22%). San Jose wiki 3,097 vs WMO 3,515 (+14%),
clear+probably 3,217 (+4%), strict 3,063 (-1%).
So WMO satellite runs high vs old station bright-sunshine; clear+probably
clear is closest overall; strict clear-only undershoots on the coast
because any detected cloud/cirrus/fog anywhere in a 2-km pixel disqualifies,
whereas a station only needs the solar disc unobscured. Strict is kept as
headline per Angli's requested rigor, with the other definitions as toggles.

Strict annual: SF Sunset 1,938, SF Downtown 2,377, Pacifica 1,978,
Half Moon Bay 2,023, Walnut Creek 3,065, Concord 3,102, San Jose 3,063,
Napa 2,912, Santa Rosa 2,863. July strict: Walnut Creek 398 h vs
SF Sunset 178 h (gap 220 h, vs 112 h under WMO) - coastal-inland gap
persists and widens under strict definition. County strict means:
Santa Clara 3,013, Solano 3,000, Contra Costa 2,969, Napa 2,949,
Alameda 2,899, Sonoma 2,855, Marin 2,625, San Mateo 2,548,
San Francisco 2,201.
Caveat: two Point Reyes-area pixels have implausibly low strict values
(340/618 h/yr; WMO ~2,450) - likely persistent coastal cloud-classification
artifact; they saturate at the low end of the color scale.
HSDS note: endpoint moved to developer.nlr.gov; developer.nrel.gov hung.

## Cloud-mask artifact correction (2026-12-19)

Isolated low patches in the South Bay (salt ponds / bay shore, e.g.
37.42,-122.05, 37.42,-121.99, 37.50,-122.01) and elsewhere (Grizzly Bay
38.10,-122.07/-122.05, San Pablo Bay shore, SF bay shore) were **not** a
pipeline/math bug and not real microclimate: they are an NSRDB cloud_type
classification artifact over bright water/salt surfaces. Evidence (raw
HSDS re-read, Aug 2019, 37.42,-122.05 vs pixel 2 km west): cloud_type Clear
37% of daytime samples (Fog 23%, Probably Clear 30%) vs 87% Clear at the
neighbor, yet DNI>120 fraction 0.906 vs 0.904 and mean daytime GHI 542 vs
550 W/m2 — irradiance identical, only the cloud mask disagrees. The same
pixel classifies normally from 2021 on; Grizzly Bay pixels were classified
Fog 67% of Aug 2019 daytime vs 0.2% at a neighbor, normal from 2021.
Strict annual values at such pixels were 200-550 h/yr below neighbors while
WMO/GHI were within ~10-60 h/yr / ~0.1 kWh/m2/day. Pixel index/lat-lon
mapping, month assignment, zenith filter and sampling weights were checked
and are not the cause; fresh HSDS reads reproduce the stored aggregates.

Fix (`finalize_corrected.py`): per pixel x year x month, flag strict and
clear+probably values >40 h/month below the 12-neighbor median while WMO
deficit >-20 h/month and GHI deficit >-0.25 kWh/m2/day, or deficit
<-80 h/month and >4x the WMO deficit with GHI deficit >-0.7 (extreme
Grizzly Bay case). Replace flagged values with neighbor median (excluding
flagged cells, two iterations) scaled by pixel/neighbor WMO ratio clipped
to 0.9-1.1. Result: 1,899 strict pixel-month-years corrected across 465
pixels (253 clear+probably pixel-month-years, 45 pixels); annual strict
changed >50 h at 89 pixels, >100 h at 36; worst South Bay pixel
37.50,-122.01: 2,478 -> 2,702 h/yr; 37.42,-122.05: 2,509 -> 2,720;
Grizzly Bay pair 2,185 -> ~2,730. County strict means move only +1 to
+21 h/yr (SF +21, San Mateo +10, others <=+7). Raw values retained in
pixels.csv (`*_raw` columns, `flag`, `corrected_pixel_months`).

Two Point Reyes pixels (38.00,-123.01 and 38.00,-122.99; raw strict
618/340 h/yr, WMO also ~650 h/yr below neighbors) are masked as no-data
(grey, flag=2): cloud classification there collapsed from 2021 (Water-cloud
88% of Aug 2021 daytime) and contaminates even irradiance, so no honest
estimate exists from this dataset alone. Remaining large neighbor gradients
are coastal fog transitions where WMO/GHI drop together — real, untouched.

## City labels + high-resolution shoreline (2026-12-19)

- **City labels:** 143 places from U.S. Census Bureau TIGER/Line 2024
  place internal points (`cities.json`, built by `build_boundaries.py`;
  San Francisco's internal point is overridden to the city proper because
  the place polygon includes the Farallon Islands). Tiered by prominence
  (21 tier-1 major cities visible from zoom 8, 46 tier-2 from zoom 10,
  76 tier-3 towns from zoom 11), font size scales with zoom, and labels
  are decluttered in screen space on every zoom/pan so they never
  overlap; label pane is pointer-events:none so pixel hover is unaffected.
  Toggle in the sidebar (default on).
- **Shoreline/counties:** `counties.geojson` rebuilt from TIGER/Line 2024
  county polygons (simplified ~5 m) plus a shoreline MultiLineString
  extracted from area-water polygons (bay/estuary + ocean/sea boundary
  within ~33 m of land, simplified ~11 m), coordinates rounded to 5
  decimals. Before: 8.1 KB / 357 points. After: ~573 KB / ~26,200 points
  (13,033 county + 13,184 shoreline). Shoreline drawn darker blue,
  county lines grey, both weights scale with zoom. Pixel data unchanged.
