# -*- coding: utf-8 -*-
"""
Rain water that collects in low ground, away from any overflowing nullah.

The elevation model's closed depressions are found by priority-flood. In a
storm, the rain the street drains cannot carry runs off into them and fills
them up to their spill level.

An ESTIMATE, kept apart from the nullah flood: it is not part of the
calibration, the drain capacity is an assumption (no drain network data), and
a 30 m elevation model cannot see underpasses or single lanes.
"""
import heapq
import json
from functools import lru_cache

import numpy as np
import rasterio

import flood_engine

DRAIN_MM_PER_3H = 60.0      # assumed: 20 mm/hr (local drains: 12-25 mm/hr)
RUNOFF = 0.6
MIN_CELLS = 3               # smaller pits are mostly elevation noise
MIN_PIT_DEPTH_M = 0.5
_STEPS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


@lru_cache(maxsize=None)
def _pits():
    """(list of (cells, ground heights, catchment cells), grid shape)."""
    with rasterio.open(flood_engine.DEM_PATH) as src:
        z = src.read(1).astype(float)
    rows, cols = z.shape
    filled = z.copy()
    seen = np.zeros(z.shape, bool)
    parent = np.full(z.size, -1)
    order, queue = [], []
    for r in range(rows):
        for c in range(cols):
            if r in (0, rows - 1) or c in (0, cols - 1):
                seen[r, c] = True
                queue.append((z[r, c], r, c))
    heapq.heapify(queue)
    while queue:
        level, r, c = heapq.heappop(queue)
        order.append(r * cols + c)
        for dr, dc in _STEPS:
            y, x = r + dr, c + dc
            if 0 <= y < rows and 0 <= x < cols and not seen[y, x]:
                seen[y, x] = True
                filled[y, x] = max(z[y, x], level)
                parent[y * cols + x] = r * cols + c
                heapq.heappush(queue, (filled[y, x], y, x))

    deep = (filled - z) > 0
    label = np.full(z.size, -1)
    pits = []
    for start in np.flatnonzero(deep):
        if label[start] >= 0:
            continue
        label[start] = len(pits)
        stack, cells = [start], []
        while stack:
            cell = stack.pop()
            cells.append(cell)
            r, c = divmod(cell, cols)
            for dr, dc in _STEPS:
                y, x = r + dr, c + dc
                if 0 <= y < rows and 0 <= x < cols and deep[y, x] and label[y * cols + x] < 0:
                    label[y * cols + x] = len(pits)
                    stack.append(y * cols + x)
        pits.append(np.array(cells))

    # Each cell drains to the first depression downstream of it.
    sink = np.full(z.size, -1)
    for cell in order:                       # downstream cells come first
        if label[cell] >= 0:
            sink[cell] = label[cell]
        elif parent[cell] >= 0:
            sink[cell] = sink[parent[cell]]
    catchment = np.bincount(sink[sink >= 0], minlength=len(pits))

    zf, ff = z.ravel(), filled.ravel()
    kept = [(cells, zf[cells], int(catchment[i]), float(ff[cells].max()))
            for i, cells in enumerate(pits)
            if len(cells) >= MIN_CELLS and (ff[cells] - zf[cells]).max() >= MIN_PIT_DEPTH_M]
    return kept, z.shape


def depth_grid(rain_mm, drain_share=1.0):
    """Depth (m) of collected rain water at every cell."""
    pits, shape = _pits()
    depth = np.zeros(shape[0] * shape[1])
    excess_m = max(0.0, rain_mm - DRAIN_MM_PER_3H * drain_share) / 1000
    if excess_m:
        for cells, ground, catchment, spill in pits:
            # water depth (summed over cells) that this pit's runoff amounts to
            volume = excess_m * RUNOFF * catchment
            low, high = ground.min(), spill
            if np.maximum(0, spill - ground).sum() > volume:
                for _ in range(30):
                    mid = (low + high) / 2
                    if np.maximum(0, mid - ground).sum() > volume:
                        high = mid
                    else:
                        low = mid
            depth[cells] = np.maximum(0, high - ground)
    return depth.reshape(shape)


@lru_cache(maxsize=None)
def _building_cells():
    west, south, east, north = flood_engine.get_dem_bounds()
    rows, cols = _pits()[1]
    with open("buildings.geojson", encoding="utf-8") as f:
        features = json.load(f)["features"]
    out = []
    for ft in features:
        ring = ft["geometry"]["coordinates"]
        while isinstance(ring[0], list) and isinstance(ring[0][0], list):
            ring = ring[0]
        lon, lat = np.mean(np.atleast_2d(ring)[:, :2], axis=0)
        r, c = int((north - lat) / (north - south) * rows), int((lon - west) / (east - west) * cols)
        if 0 <= r < rows and 0 <= c < cols:
            out.append((r, c))
    return np.array(out).T


def report(water_level_m, rain_mm, drain_share=1.0):
    """Map image and counts of rain water ponding outside the nullah flood."""
    hand, _ = flood_engine.load_dem()
    wet = depth_grid(rain_mm, drain_share) >= flood_engine.MIN_FLOOD_DEPTH_M
    # Channel beds and ground the nullah already floods are not counted twice.
    wet &= (hand > 1.0) & (hand > flood_engine.flood_limit(water_level_m))
    rows, cols = _building_cells()
    return {
        "image": flood_engine.render_flood_png_base64(wet, color=(147, 51, 234)) if wet.any() else None,
        "cells": int(wet.sum()),
        "area_ha": round(float(wet.sum()) * flood_engine.PIXEL_AREA_M2 / 10000, 1),
        "building_count": int(wet[rows, cols].sum()),
        "drain_mm_per_hr": round(DRAIN_MM_PER_3H * drain_share / 3),
    }
