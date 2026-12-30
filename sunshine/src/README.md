# World Sunshine Map (started as the Bay Area Sunshine Map)

Published at https://anglil.github.io/sunshine/ with a tab in the homepage
left sidebar. Three maps share one page: the original 2 km sunshine map of
the nine Bay Area counties (Alameda, Contra Costa, Marin, Napa, San
Francisco, San Mateo, Santa Clara, Solano, Sonoma), a world sunshine map at
variable resolution, and, in the World view only, a map of where the
climate lets a coconut palm survive unassisted. This file began as the Bay
Area README and grew by dated sections below; the list that follows is the
current state.

## What the page loads (2026-12-28)

- `index.html` — the page: Leaflet 1.9.4, canvas layers, hover readout; the
  side panel documents every layer.
- `data_fix5.json.gz.b64` — Bay Area NSRDB 2 km pixels, 2019–2025: the 4,733
  county pixels plus water-fill, observed nearshore-ocean and modeled
  offshore pixels (13,862 in all; each is flagged in the readout).
  `counties.geojson` (nine counties, TIGER shoreline) and `bay_osm.b64`
  (OpenStreetMap water, coast and roads) draw the Bay basemap.
- `global_data.b64.part0`–`part16` — the ERA5 0.25° sunshine backbone,
  2020–2022.
- `varres_index5.json` with `tiles_canada_fix6/`, `tiles_conus_fix5/`,
  `tiles_conus/`, `tiles_msg_fix5/`, `tiles_msg/` and `tiles_ratio/` — the
  variable-resolution world tiles (see "Variable resolution" below). The
  Canada set is drawn first, so `varres/mask_canada_over_conus.py` keeps its
  modeled water fill off cells the CONUS product observes; rerun it after
  any rebuild of `tiles_canada_fix6/`.
- `coastline10.b64.part0`–`part1`, `coastline_global.geojson` — Natural
  Earth 10 m and 50 m coastlines; `cities.json`, `cities_global.json` —
  labels.
- Coconut layers, loaded together: `coconut_temp_025_v3.b64` (ERA5 freeze
  minimum, land-capped coldest month, annual mean), `coconut_bio_025_v3.b64`
  (WorldClim night minimum and land flag), `coconut_deep_bay_v1.b64`,
  `coconut_frac_025_v1.b64` (the tint), `coconut_wet_025_v1.b64` and
  `coconut_gate_fine_v1.b64` (the cool-wet gate's inputs and decision), and
  `coconut_boundary_v13.geojson.gz.b64` (the line). They are built by
  `build_bio_layers.py` and `build_fine_coconut.py`, in CI
  (`.github/workflows/build_coconut_elevation.yml`,
  `build_fine_coconut.yml`); `coconut_fine_sites.json` holds that build's
  point verdicts for `check_sites.py`.

Kept but not loaded: `coconut_elev_025_v1.b64` and `coconut_vpd_025_v1.b64`
(criteria that were tested and rejected, as the page explains) and
`varres_index4.json` (the input `varres/build_fill6.py` was run on).
Superseded generations — `data.json`, `data_fix3.json`, `data_fix4.json`,
`varres_index.json` to `varres_index3.json`, the v1–v2 coconut temperature
and bioclim planes, boundary v11, and the `tiles_canada`,
`tiles_conus_fix3/4` and `tiles_msg_fix3/4` tile sets — were removed from the
served folder on 2026-12-28 and remain in git history.

Checks: `node src/check_page_loads.js`, `node src/check_layers_load.js`,
`python3 src/check_sites.py`, `python3 src/screen_occurrences.py --selftest`
(or with a GBIF occurrence.txt), and `python3 src/build_fine_coconut.py
--selftest`.

Paper (Liu, "A thermal envelope for unassisted Cocos nucifera survival"):
`python3 src/cross_validate.py` reproduces the leave-one-out and spatially
blocked cross-validation of its § 2.4 and § 3.2 (90/91 and 87/91 over 68
blocks); `python3 src/figure_world.py` and `python3 src/figure_zooms.py`
draw Figures 1 and 2 from the committed files alone, at the 7-inch page
width and 8-point type the journal asks for.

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

## Files (original Bay Area build, 2026-12-18)

- `index.html` — interactive map (Leaflet + canvas pixel layer, month and
  metric toggles, hover readout). Deployed to `sunshine/` in the
  anglil.github.io repo together with `data.json` and `counties.geojson`.
- `data.json` — per-pixel annual + monthly sunshine hours and GHI (since
  replaced by `data_fix5.json.gz.b64`; see the list at the top).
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

## Global expansion (2026-12-20)

Angli asked to expand the map to the whole world without other changes,
maintaining aesthetics and rigor. Reality check on sources: NSRDB PSM v4
geostationary domains exist beyond CONUS — GOES full-disc (Americas,
2 km/10 min, 2018-2025, 9.46M pixels), MSG/Meteosat (Europe/Africa,
15 min, to 2022, 2.69M pixels), Himawari-8 (Asia-Pacific, 10 min, to
2020, 8.68M pixels), plus a polar product (hourly, 3.88M pixels) — all
with cloud_type/DNI/GHI, but they share no common multi-year period
(Himawari ends 2020, MSG ends 2022), leave polar gaps, and native
global aggregation is ~20M+ pixels, far beyond static hosting.

Staged solution shipped: a global ERA5 layer underneath, Bay Area
NSRDB layer unchanged on top at zoom >= 8.

- **Global source:** ERA5 reanalysis (Copernicus/ECMWF) via the public
  ARCO-ERA5 zarr archive on Google Cloud Storage, 0.25-degree hourly,
  variables total_cloud_cover, surface_solar_radiation_downwards,
  total_sky_direct_solar_radiation_at_surface.
- **Years/sampling:** 2020-2022, sampled every 12 hours with the UTC
  offset rotating +1 h/day (12-day cycle covers every local hour
  equally), each sample weighted 12 h. Sampling was reduced from
  6-hourly after sustained download bandwidth measured ~3 MB/s
  (full 6-hourly/5-year pull would have been ~42 GB / ~3 h).
  Monthly cell values rest on ~180 samples; expect sampling noise of
  order 10-20 h/month in cloudy regions, less in deserts.
- **Definitions (calibrated proxies, labeled on the page):** first
  version used ERA5 total_cloud_cover thresholds (strict <= 1%) and
  DNI derived from direct radiation; validation rejected it — ERA5
  grid-box cloud fraction is far harsher than a satellite pixel mask
  (SF strict 1,046 h vs NSRDB 2,377 h, Singapore 0 h) and grid-mean
  direct flux overstates station sunshine (London 2,678 h vs 1,675 h).
  Thresholds were recalibrated (`calibrate_global.py`, 242 samples of
  2021, sweep vs NSRDB SF/Walnut Creek and station sunshine):
  strict = clear-sky index (ssrd/ssrd_clear_sky) > 0.90, clear+probably
  = CSI > 0.82, WMO sunshine proxy = direct radiation > 50% of
  clear-sky direct, all with sun up and clear-sky flux > 20 W/m2;
  GHI = mean daily kWh/m2/day. Calibration: SF strict 2,389 vs NSRDB
  2,377, Walnut Creek 3,077 vs 3,065; London sunshine proxy 1,919 vs
  station 1,675, Singapore 2,136 vs ~2,050, Yuma 3,692 vs ~4,015.
  Still a modeled-radiation proxy, not a per-pixel cloud mask; the
  readout names the layer for every value.
- **Grid shipped:** 0.5-degree cells (360x720), area-weighted mean
  aggregation from 0.25-degree, quantized uint8 (monthly hours / 3,
  GHI / 0.04), gzip+base64 text (`global_data.b64`) because the GitHub
  connector snapshot push is UTF-8-only and capped at 16 MiB.
  Rendering is a canvas tile pyramid: 4/2/1-degree means at low zooms
  (means, never interpolation), 0.5-degree at zoom >= 5, exact cell
  footprints with shared edges (no overlap). Hover always reports the
  underlying 0.5-degree cell.
- **Labels/coastline:** Natural Earth populated places (6,025 cities,
  tiered by scalerank/population, viewport-rendered, decluttered,
  max ~110 labels) and Natural Earth 50m coastline simplified to
  ~0.02 degrees. Bay Area TIGER labels/shoreline unchanged at high
  zoom. Basemap switched to CARTO light_nolabels to avoid duplicate
  labels. Sidebar tab renamed "World Sunshine"; World/Bay Area view
  buttons added; initial view is the world.
- **Live overlay:** unchanged NOAA nowCOAST GOES/MRMS, now labeled
  Americas-only; Auto day/night choice uses local solar time at map
  center instead of Pacific time.
- **Color scale:** fixed absolute global ranges (strict annual
  0-4200 h, clear+probably 0-4300, WMO 0-4300, GHI 0-8; monthly
  0-720/750/750 h, GHI 0-11 (data maxima 4,109/4,171/4,198 h/yr)) so desert strict values above 3,200 h/yr
  do not saturate. Palette is 33 stops (3x the original 11)
  interpolated in CIE Lab space between multi-hue anchors
  (deep blue -> teal -> green -> yellow -> orange -> red -> magenta);
  adjacent-stop delta-E 5.7-16.3, and 3,200 vs 3,600 vs 4,000 h map to
  clearly distinct colors. Same palette/scale on global and Bay Area
  layers, never renormalized per view; legend has 9 ticks. Bay Area
  values are unchanged, only their colors sit on the wider scale.
- **Limits:** 0.5-degree cells smooth coasts/mountains/fog gradients;
  polar cells beyond ~85 degrees latitude are outside the web
  projection; radiation variables are preceding-hour accumulations; month assigned by UTC date.
- **Next step for full fidelity:** aggregate NSRDB GOES full-disc +
  MSG + Himawari at native resolution for their overlapping year
  (2020) or per-domain latest years, tile the result, and replace the
  ERA5 proxy region by region with definition labels per domain.
  That is a multi-GB HSDS pull and a tile-hosting change, not a
  static-file update.

Scripts: `aggregate_global.py`, `calibrate_global.py`, `finalize_global.py`,
`build_global_labels.py`; stats in `global_stats.json`.

## Cross-region validation (2026-12-20)

Question: can Bay Area (NSRDB 2 km, 2019-2025) and global/European
(ERA5 0.5 deg, 2020-2022 proxy) numbers be compared apple-to-apple on
the same absolute color scale?

## Approach 1 — Wikipedia station sunshine, 80 cities

`collect_wiki_sunshine.py` -> `wiki_sunshine.csv` (80/80 cities, annual +
12 monthly; Europe 29, North America 14, Asia 13, Oceania 7,
Africa/Middle East 9, South America 8; see `wiki_notes.md` for station,
period and source heterogeneity — table period is usually 1991-2020 but
sunshine-specific periods are often 1961-1990/1981-2010, SF 1961-1974).
`analyze_validation.py` -> `validation_merged.csv`,
`validation_stats.json`, `monthly_comparison_wiki.csv`.

Map / Wikipedia annual ratio (median; mean bias % in brackets):

| region | n | strict | clear+probably | sun (WMO proxy) |
|---|---|---|---|---|
| Europe | 29 | 0.74 (-27%) | 0.99 (-3%) | 1.18 (+16%) |
| North America | 14 | 0.73 (-26%) | 0.93 (-10%) | 1.04 (+3%) |
| Asia | 13 | 0.79 (-30%) | 1.03 (0%) | 1.20 (+25%) |
| Oceania | 7 | 0.52 (-45%) | 0.82 (-23%) | 0.99 (+1%) |
| Africa/ME | 9 | 0.85 (-21%) | 1.00 (-5%) | 1.09 (+12%) |
| South America | 8 | 0.62 (-36%) | 0.88 (-7%) | 1.22 (+27%) |
| ALL | 80 | 0.74 (-29%) | 0.97 (-6%) | 1.12 (+14%) |

Overall sun: MAE 373 h, RMSE 461 h, r=0.84 (Europe r=0.93, MAE 345 h;
North America r=0.94, MAE 202 h). Bay Area anchors: NSRDB sun / wiki =
1.09 (SF Downtown 3,347/3,062), 1.14 (San Jose 3,515/3,097); ERA5 sun /
wiki there = 1.06 / 1.12. Strict is a different quantity from station
bright sunshine (whole-pixel clear vs solar disc unobscured), so
strict/wiki ~0.74 in both Europe and North America is the relevant
comparability signal: the strict scale does not break between Europe
and North America. Oceania/tropics strict ratios (~0.5) reflect
convective/broken-cumulus regimes where CSI>0.90 hours are rare
relative to bright-sunshine duration.

Monthly: Europe sun/wiki median ratio is highest in late winter/spring
(Feb 1.32, Mar 1.39) and ~1.10-1.14 in summer; North America ~0.95-1.07
most months. No latitude/climate predictor of the annual sun ratio
generalized in leave-one-region-out validation (log-ratio RMSE 0.137
intercept-only vs >=0.138 for broken-cloud/latitude/GHI models,
excluding Lima/Quito outliers), so a fitted regime correction would be
overfitting to wiki period/source heterogeneity.

## Approach 2 — independent satellite radiation (NASA POWER/CERES + PVGIS-SARAH3)

See `../validation2/notes.md` (54 locations, period-matched 2020-2022;
PVGIS-ERA5 points flagged circular and excluded).

- GHI: Europe ERA5 bias +0.2% vs NASA/CERES and +0.5% vs SARAH3
  (MAE ~0.10-0.13 kWh/m2/day, r=0.993); Bay Area ERA5-NSRDB GHI in
  matched cells -0.003 (MAE 0.041). Double difference Europe vs Bay
  Area cells ~-0.09. No GHI correction warranted; regional
  comparability ~+/-0.1 kWh/m2/day.
- Strict: Europe residual conditional on NASA monthly clear-sky index
  ~0.000 of daylight (California +0.02..+0.05); hourly ERA5-NASA
  CSI-strict +207 h Europe vs +101 h California sensitivity. Tropics/
  Africa strict is the outlier regime (-0.09 of daylight conditional
  residual), i.e. likely understated there, not in Europe.
- Sun: ERA5 sun is 185 h below SARAH3 hourly DNI>120 in Europe and
  208 h above NASA ratio-threshold hours; the two satellite DNI>120
  products disagree by 316 h in Europe, and satellite DNI>120 exceeds
  NSRDB WMO in the Bay Area by 71-554 h. ERA5 sun already sits between
  station sunshine and satellite DNI>120. Definition/product spread
  ~+/-150-250 h dominates any Europe-specific signal.

## Correction decision: no numeric regional correction

Applying e.g. a Europe sun factor of ~0.94 (to force the wiki ratio
from 1.18 to the Bay Area NSRDB ratio ~1.11) would move ERA5 sun
further from SARAH3 DNI>120, create continent-boundary discontinuities,
and fit wiki period/instrument heterogeneity rather than a demonstrated
ERA5 bias. GHI and strict need no Europe correction on either
approach. Coverage, values and the fixed absolute color scale are
therefore preserved unchanged; instead the page/README now state the
validated comparability and uncertainties:

- GHI Europe<->Bay Area: ~+/-0.1 kWh/m2/day regionally.
- Strict Europe<->North America: same wiki ratio (~0.74) and ~0
  conditional residual vs NASA CSI; absolute strict carries
  +/-100-200 h product/definition spread; convective tropics/Oceania
  strict likely understated relative to bright-sunshine yardsticks.
- Sun: satellite/proxy sunshine runs ~+14% vs Wikipedia station
  normals globally (+16% Europe, +3% North America, Bay Area NSRDB
  +9..+14%); cross-region sun uncertainty ~+/-150-250 h. Compare sun
  values as satellite-definition sunshine, not station normals.

Examples (wiki / map sun / map strict): London 1,675 / 1,735 / 992;
Paris 1,717 / 2,052 / 1,330; Berlin 1,759 / 1,863 / 1,121;
Madrid 2,744 / 2,966 / 2,263; Rome 2,724 / 3,207 / 2,354;
SF 3,062 / 3,251 global (3,347 NSRDB) / 2,574 global (2,390 NSRDB
downtown); Tokyo 1,927 / 2,150 / 1,250; Sydney 2,639 / 2,358 / 1,373;
Cairo 3,451 / 3,712 / 3,142.

## Global granularity 0.25° + live overlay scope (2026-12-20)

- Live nowCOAST overlay is Bay Area view only: controls hidden and layer
  removed in World view; switching back to Bay Area restores it.
- Global layer upgraded from 0.5° aggregation to ERA5 native 0.25°
  (720x1440 = 1,036,800 cells, ~28 km N-S, ~28 km E-W at equator,
  ~19 km E-W at 45°), same 2020-2022 samples/definitions/quantization.
  Value = nearest ERA5 grid point to cell centre. Shipped as
  `global025_data.b64.part0-16` (24.4 MB base64, west-delta + gzip;
  raw 49.8 MB). Pyramid means 0.5/1/2/4° at coarse zooms, native
  0.25° from zoom 6. Spot checks vs 0.5°: SF strict 2574->2504,
  London 992->1136, Madrid 2263->2304, Tokyo 1250->1260 (finer cells
  move coastal/urban values; definitions unchanged).
- True global 2 km (Bay Area grade): ~30M+ land pixels x 12 months x
  4 metrics. At 1 byte/value that is ~1.4 GB raw land-only (~7 GB
  including oceans at 0.02°), before tiles/pyramid overhead; even
  gzip+delta at the ratio achieved here (~0.37 of raw) implies
  ~0.5 GB+ shipped, versus GitHub Pages practical limits (~1 GB repo,
  100 MB/file, bandwidth soft cap) and multi-minute page loads.
  It needs on-demand tiling: PMTiles or per-region tiles on
  range-request/object hosting (e.g. Cloudflare R2 / S3+CloudFront),
  fetched by viewport/zoom, generated from NSRDB geostationary
  domains (GOES Americas 2 km 2018-2025, Meteosat Europe/Africa
  ~4 km to 2022, Himawari Asia-Pacific to 2020) with ERA5 filling
  polar/ocean gaps, plus harmonization of disjoint year ranges and
  cloud_type definitions across satellites, validated per domain
  against station/wiki values as done for ERA5. Estimated tile
  count at zoom 8-10 land coverage: tens of thousands of tiles;
  generation is a batch HPC/cloud job (HSDS throttling observed),
  not a static-file push. Not faked by interpolation here.

## Variable resolution (2026-12-20)

Angli: world-map patches should be as fine as data sources allow,
not uniform worldwide (US finer than Turkmenistan if possible).
Algorithm: multi-source fusion with honest per-patch provenance.

| Region | Patch | Source | Years | Strict definition | Status |
|---|---|---|---|---|---|
| Bay Area | 0.02° (~2 km) | NSRDB GOES CONUS native, full aggregation | 2019-2025 | cloud_type==0 | observed |
| North America (CONUS domain) | 0.06° (~6.7 km) | NSRDB GOES native pixel sampled on 0.06° lattice (290,878 land pixels) | 2020, 2 samples/day rotating hour (732 samples/pixel) | cloud_type==0 | observed, sampled |
| Europe/Africa/Middle East (MSG domain, to ~64°E, ~60°N) | 0.12° (~13 km) | NSRDB MSG native pixel sampled on 0.12° lattice (299,250 pixels, 926 tiles) | 2020-2022, 2/day rotating (2,192 samples/pixel) | cloud_type==0 | observed, sampled |
| Other land (Asia-Pacific, S. America, Central Asia, Russia) | 0.1° (~11 km) | ERA5 0.25° downscaled by TerraClimate srad ratio texture | ERA5 2020-2022, covariate 2020-2021 | CSI>0.90 proxy x R^beta | modeled |
| Oceans/poles | 0.25° (~28 km) | ERA5 | 2020-2022 | CSI proxy | modeled |

Why lattice sampling instead of full native aggregation: full CONUS
native pull is 2.84M pixels x 2,192 samples x 3 vars = 18.7B values;
measured HSDS throughput under demo-key throttling was ~0.23M
values/s single-request (503s under parallel load), i.e. ~23 h.
S3 bulk files are ~TB uncompressed chunk-allocated HDF5; sampled
range reads need millions of small requests / ~300 GB transfer per
variable-year. Lattice sampling keeps the exact native definition
at a coarser patch grid. Sampling uncertainty: CONUS (2/day, 2020, n=732) strict annual
RMSE ~79 h/yr vs hourly truth; MSG (2/day, 2020-2022, n=2,192)
binomial SE ~78 h/yr plus interannual SE ~68 h/yr;
monthly ~+/-25 h (day-to-day weather dominates); spatial texture
below that scale is noise, documented, not smoothed away silently.
GHI in native tiles is ERA5-downscaled (cloud+dni pulled natively;
strict/clearish/sun are native), labeled in page readout.

Downscaling (ratio method): R = TerraClimate srad (1/30°, 2020-2021
monthly) aggregated to 0.1° / cos-lat mean over containing ERA5
0.25° cell, capped [0.4,2.5] (cap fraction <0.7% of land cells).
fine = coarse x R^beta, beta fitted by within-coarse-cell regression
on Bay Area 2 km truth aggregated to 0.1° vs ERA5: strict 0.20,
clearish 0.13, sun 0.14, ghi 0.11 (logR-only; within-R2 small —
TerraClimate texture is smooth: R IQR 0.994-1.007 in Jan, 1-99pct
0.87-1.14). Elevation/coast-distance explained more within-cell
variance in the Bay Area (R2 0.12-0.21) but coefficients are
regime-specific (coastal fog) and were NOT applied globally;
refit on CONUS+MSG native across climates is the next step.
Mean R ~1 per coarse cell: downscaling redistributes, conserves
coarse means, never presents modeled texture as observed.

Tiles: 2°/1.8°/2.4° viewport-fetched tile files (delta+gzip+base64),
exact cell footprints, ERA5 backbone underneath while loading/on
failure, hover names source/resolution/native-vs-modeled.
Next steps to Bay-Area-grade everywhere: full native aggregation
per domain (needs non-demo HSDS key or batch HPC + tile hosting
beyond GitHub Pages), Himawari Asia-Pacific (ends 2020), GOES
full-disc South America, polar >60N, covariate model refit with
elevation/coast interactions validated by held-out regions.
