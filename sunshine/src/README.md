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
