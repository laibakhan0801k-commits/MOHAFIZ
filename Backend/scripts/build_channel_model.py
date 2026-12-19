# -*- coding: utf-8 -*-
"""
Builds data/channel_model.npz: the Lai Nullah channel network with a measured
or assumed capacity on every channel cell, plus the DEM window the app shows.

Input: the full-basin SRTM DEM (upstream catchment areas are only right if the
whole basin is in the grid).  python scripts/build_channel_model.py basin.tif

Capacities come from the JICA study of the basin (openjicareport.jica.go.jp
11734035_11.pdf): Table R B.6 (three kas), Table R B.7 (Lai Nullah after the
ADB improvement), section 1.2.2 (under 300 m3/s before it).
"""
import os
import sys

import numpy as np
import rasterio
from rasterio.windows import from_bounds

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import terrain_hand as th

WINDOW = (73.000, 33.590, 73.100, 33.735)   # west, south, east, north
MIN_CELLS = 200
CELL_KM2 = 795.5 / 1e6
KATTARIAN_LAT = 33.645

# Table R B.7, placed by approximate bridge latitude (today's channel).
LAI_TODAY = [(33.590, 620), (33.598, 620), (33.608, 800), (33.625, 890),
             (33.635, 880), (33.640, 690), (33.645, 640)]
LAI_BEFORE_2002 = 300.0
KAS = {"bedarawali": 730.0, "tenawali": 320.0, "saidpur": 200.0}


def main(src_path):
    with rasterio.open(src_path) as src:
        e = src.read(1).astype(float)
        e[e == src.nodata] = np.nan
        tr, profile = src.transform, src.profile
        win = from_bounds(*WINDOW, transform=tr).round_offsets().round_lengths()
    H, W = e.shape
    z = th.smooth(e)
    hand, channel, acc = th.compute_hand(z, min_cells=MIN_CELLS)
    filled = th._fill_depressions(z)
    recv = th._flow_receivers(filled, 25.7, 30.9)

    flat_f, ch, area = filled.ravel(), channel.ravel(), acc.ravel() * CELL_KM2
    lat = np.repeat(tr.f + tr.e * (np.arange(H) + 0.5), W)
    lon = np.tile(tr.c + tr.a * (np.arange(W) + 0.5), H)

    cells = np.where(ch)[0]
    cells = cells[np.argsort(flat_f[cells], kind="stable")]     # downstream first
    index = -np.ones(H * W, dtype=np.int64)
    index[cells] = np.arange(len(cells))
    down = np.array([index[recv[c]] if recv[c] >= 0 else -1 for c in cells])

    ups = [[] for _ in cells]
    for i, d in enumerate(down):
        if d >= 0:
            ups[d].append(i)

    a = area[cells]
    la, lo = lat[cells], lon[cells]
    # Kattarian Bridge: the main-stem cell just below the last big confluence.
    near = np.where((np.abs(la - KATTARIAN_LAT) < 0.004) & (lo > 73.04) & (lo < 73.07) & (a > 120))[0]
    kat = near[np.argmin(a[near])]

    group = np.zeros(len(cells), dtype=np.int8)  # 0 other, 1 Lai, 2-4 kas
    i = kat
    while i >= 0:                                 # Lai Nullah: downstream
        group[i] = 1
        i = down[i]

    def trunk(start, gid):                        # follow the biggest branch up
        i = start
        while i >= 0:
            group[i] = gid
            i = max(ups[i], key=lambda k: a[k]) if ups[i] else -1

    west, east = sorted(sorted(ups[kat], key=lambda k: -a[k])[:2], key=lambda k: lo[k])
    trunk(west, 2)                                # Bedarawali
    i, shared = east, []
    while True:                                   # Saidpur + Tenawali reach
        big = [k for k in ups[i] if a[k] > 10]
        shared.append(i)
        if len(big) >= 2:
            break
        i = max(ups[i], key=lambda k: a[k])
    ten, sai = sorted(sorted(big, key=lambda k: -a[k])[:2], key=lambda k: lo[k])
    trunk(ten, 3)
    trunk(sai, 4)
    group[shared] = 5

    # The window the app draws, and the channel cell each of its cells drains to
    r0, c0 = int(win.row_off), int(win.col_off)
    h, w = int(win.height), int(win.width)
    drain = -np.ones(H * W, dtype=np.int64)
    for c in np.argsort(flat_f, kind="stable"):
        if ch[c]:
            drain[c] = index[c]
        elif recv[c] >= 0:
            drain[c] = drain[recv[c]]
    sl = (slice(r0, r0 + h), slice(c0, c0 + w))
    wdrain = drain.reshape(H, W)[sl]
    whand = hand[sl]
    lai_basin = group == 1                        # everything draining to the Lai
    for i in range(len(cells)):                   # downstream cells come first
        if down[i] >= 0 and lai_basin[down[i]]:
            lai_basin[i] = True

    np.savez_compressed(
        os.path.join(os.path.dirname(__file__), "..", "data", "channel_model.npz"),
        hand=whand.astype(np.float32), drain=wdrain.astype(np.int32),
        area=a.astype(np.float32), z=flat_f[cells].astype(np.float32),
        down=down.astype(np.int32), group=group, lat=la.astype(np.float32),
        lon=lo.astype(np.float32), in_basin=lai_basin,
        kat_area=np.float32(a[kat]))

    out = e[sl]
    profile.update(height=h, width=w, transform=rasterio.windows.transform(win, tr))
    with rasterio.open(os.path.join(os.path.dirname(__file__), "..", "elevation.tif"), "w", **profile) as dst:
        dst.write(np.where(np.isnan(out), profile["nodata"], out).astype(profile["dtype"]), 1)

    print("window", w, "x", h, "channel cells", len(cells))
    print("Kattarian", round(float(a[kat]), 1), "km2 at", round(float(la[kat]), 4), round(float(lo[kat]), 4))
    for g, n in enumerate(["other", "lai", "bedarawali", "tenawali", "saidpur", "shared"]):
        m = group == g
        if g and m.any():
            print(n, m.sum(), "cells, max area", round(float(a[m].max()), 1), "lon", round(float(lo[m][np.argmax(a[m])]), 3))


if __name__ == "__main__":
    main(sys.argv[1])
