# -*- coding: utf-8 -*-
"""
Desilting, unblocking and widening act on the nullah where they are placed:
the treated channel cells carry more water, so less spills there and only the
ground draining to those cells changes. Impact is then reported per nullah.

No survey of channel depth or width is available, so the sizes below are
ASSUMPTIONS and the results are estimates. Side streams that back up from a
treated nullah change with it; the extra flow sent downstream is ignored.
"""
import math

import numpy as np

import channel_model as cm
import flood_engine
from site_check import NAMES, _MX, _MY

ACTIONS = ("desilt", "clearDrains", "widenChannel")
ASSUMED_DEPTH_M = 5.0
ASSUMED_WIDTH_M = {1: 30.0}       # Lai Nullah; every other stream 10 m
OTHER_WIDTH_M = 10.0


def _number(params, keys, default):
    for key in keys:
        if params.get(key):
            return float(params[key])
    return default


def _reach(lon, lat, length_m):
    """Channel cells of the nearest main stream within the treated length."""
    d = cm.data()
    dist = np.hypot((d["lon"] - lon) * _MX, (d["lat"] - lat) * _MY)
    near = np.where(dist <= 200)[0]
    if not len(near):
        return near
    close = near[dist[near] <= dist[near].min() + 60]
    main = close[np.argmax(d["area"][close])]
    cells = np.where((dist <= max(length_m / 2, 45)) & (d["group"] == d["group"][main]))[0]
    return cells if len(cells) else np.array([main])


def stage_drop(actions, water_level_m, clean_mm=None):
    """Grid (m) by which the water above the banks falls, or None. Actions are
    dicts with type, lon, lat, params. Not used for river overflow, where the
    flood height is an input. `clean_mm` is the storm before an all-nullah
    blockage was folded into water_level_m; unblocked reaches return to it."""
    if water_level_m >= cm.RIVER:
        return None
    works = [a for a in actions if a.get("type") in ACTIONS and a.get("lon") is not None]
    if not works:
        return None
    d = cm.data()
    rain_mm, code, remaining = cm.split_level(water_level_m)
    before = cm.remaining_per_cell(code, remaining) if code else np.ones(len(d["area"]))
    open_share = before.astype(float).copy()
    deepen = np.ones(len(d["area"]))
    widen = np.ones(len(d["area"]))
    cleared = np.zeros(len(d["area"]), bool)
    for a in works:
        p = a.get("params") or {}
        length = _number(p, ("length", "sectionLength", "section_length_m", "length_m"),
                         30 if a["type"] == "clearDrains" else 100)
        cells = _reach(a["lon"], a["lat"], length)
        if not len(cells):
            continue
        if a["type"] == "clearDrains":
            open_share[cells] = 1.0
            cleared[cells] = True
        elif a["type"] == "desilt":
            silt = _number(p, ("depthToRemove", "depth_m"), 0.5)
            factor = (1 + silt / ASSUMED_DEPTH_M) ** (5 / 3)
            deepen[cells] = np.maximum(deepen[cells], factor)
        else:
            new_width = _number(p, ("newWidth", "new_width_m"), 15)
            for c in cells:
                now = ASSUMED_WIDTH_M.get(int(d["group"][c]), OTHER_WIDTH_M)
                widen[c] = max(widen[c], new_width / now)
    old = cm.channel_stage(rain_mm, remaining=before)
    new = cm.channel_stage(rain_mm, remaining=open_share, capacity_factor=deepen * widen)
    if clean_mm is not None and clean_mm < rain_mm and cleared.any():
        clean = cm.channel_stage(clean_mm, capacity_factor=deepen * widen)
        new = np.where(cleared, np.minimum(new, clean), new)
    drop = np.maximum(0.0, old - new)
    drain = d["drain"]
    return np.where(drain >= 0, drop[np.maximum(drain, 0)], 0.0)


def per_nullah(before_mask, after_mask):
    """Flooded area before and after for each nullah that causes flooding."""
    d = cm.data()
    drain = d["drain"]
    group = np.where(drain >= 0, d["group"][np.maximum(drain, 0)], -1)
    area = flood_engine.PIXEL_AREA_M2
    named = {}
    for g in np.unique(group[before_mask]):
        if g < 0:
            continue
        name = NAMES.get(int(g), "Side streams and gullies")
        cells = group == g
        row = named.setdefault(name, [0, 0])
        row[0] += int((before_mask & cells).sum())
        row[1] += int((after_mask & cells).sum())
    return [{"name": name,
             "flooded_before_m2": round(b * area),
             "flooded_after_m2": round(min(a, b) * area),
             "saved_m2": round(max(0, b - a) * area),
             "saved_percent": round(100 * max(0, b - a) / b, 1)}
            for name, (b, a) in sorted(named.items(), key=lambda kv: -kv[1][0])]
