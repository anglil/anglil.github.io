#!/usr/bin/env python3
"""Stop the Canada tiles' modeled fill from covering observed CONUS cells.

The problem. canada_fix6 is first in varres_index5.json, so wherever it has a
value it is drawn and read out ahead of conus_fix5 and conus. Its raw source,
the GOES Full Disc product clipped to Canada and in-domain Alaska, had no data
over the United States; build_fill6.py then filled every empty cell within
200 km of a native one as if it were offshore water, US land included. So
along the whole northern border -- Maine, upstate New York, Michigan,
Minnesota, North Dakota, Washington -- the map showed that modeled fill in
place of the CONUS product's observations: 15,518 cells in 45 tiles, up to 12%
off (northern Michigan 1,444 h strict against 1,644 observed).

The repair. The two raw products never overlap (no cell is native in both), so
any canada_fix6 cell where raw CONUS has data is fill, and it is set to no-data
(255). The CONUS observation underneath then shows, as the side panel says it
should ("CONUS product for the US/Mexico/Caribbean, GOES Full Disc product for
Canada"). Canada's native cells and its fill over open water and Canadian land
are untouched, and so is every other domain. Tile counts in the index are
updated, and a tile left empty is dropped.

Idempotent: a second run changes nothing. Run from the repo root or anywhere:
    python3 sunshine/src/varres/mask_canada_over_conus.py
"""
import base64
import gzip
import json
import os

import numpy as np

SUN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX = os.path.join(SUN, "varres_index5.json")
NODATA = 255


def load_tile(dom, tx, ty):
    n, p = dom["cells"], dom["planes"]
    raw = gzip.decompress(base64.b64decode(open(
        os.path.join(SUN, dom["dir"], f"{tx}_{ty}.b64")).read()))
    b = np.frombuffer(raw, dtype=np.uint8).reshape(p, n, n).astype(np.int64)
    return (np.cumsum(b, axis=2) & 255).astype(np.uint8)    # undo west delta


def encode_tile(arr):
    """Inverse of load_tile, as in build_fill6.encode_tile."""
    a = arr.astype(np.int64)
    d = a.copy()
    d[:, :, 1:] = (a[:, :, 1:] - a[:, :, :-1]) & 255
    return base64.b64encode(gzip.compress(d.astype(np.uint8).tobytes(), 9)).decode()


def main():
    index = json.load(open(INDEX))
    dom = {d["id"]: d for d in index["domains"]}
    can, con = dom["canada_fix6"], dom["conus"]
    for k in ("res", "tileDeg", "cells"):
        assert can[k] == con[k], f"grids differ on {k}"
    conus_tiles = {(t[0], t[1]) for t in con["tiles"]}
    kept, masked, dropped, touched = [], 0, [], 0
    for tx, ty, count in can["tiles"]:
        if (tx, ty) not in conus_tiles:
            kept.append([tx, ty, count])
            continue
        tile = load_tile(can, tx, ty)
        observed = load_tile(con, tx, ty)[0] != NODATA      # raw CONUS has data
        over = observed & (tile[0] != NODATA)
        if over.any():
            tile[:, over] = NODATA
            masked += int(over.sum())
            touched += 1
            left = int((tile[0] != NODATA).sum())
            path = os.path.join(SUN, can["dir"], f"{tx}_{ty}.b64")
            if left == 0:
                os.remove(path)
                dropped.append(f"{tx}_{ty}")
                continue
            with open(path, "w") as f:
                f.write(encode_tile(tile))
            count = left
        kept.append([tx, ty, count])
    can["tiles"] = kept
    with open(INDEX, "w") as f:
        json.dump(index, f)
    print(f"canada_fix6: {masked:,} fill cells over observed CONUS set to no-data "
          f"in {touched} tiles; {len(dropped)} tiles left empty and dropped "
          f"{dropped if dropped else ''}; {len(kept)} tiles remain")


if __name__ == "__main__":
    main()
