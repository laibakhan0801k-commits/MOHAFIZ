# -*- coding: utf-8 -*-
"""
Is a prevention measure worth placing at this point, and can it go there?

Two kinds of check:
  nullah  peak flow of the simulated storm against the channel capacity used
          by the flood model (channel_model.py)
  land    what OpenStreetMap has mapped there, and how much room is free

OpenStreetMap rarely records who owns a piece of land. Where it does not, the
answer says so instead of guessing.
"""
import json
import math
from functools import lru_cache

import numpy as np
from shapely.geometry import LineString, Point, shape
from shapely.ops import transform
from shapely.strtree import STRtree

import channel_model as cm
import flood_engine

_LAT0 = 33.66
_MX = 111320 * math.cos(math.radians(_LAT0))
_MY = 111320

NULLAH_ACTIONS = ("desilt", "clearDrains", "widenChannel", "embankment",
                  "removeEncroachment", "warningGauge")
LAND_ACTIONS = ("retentionPond", "greenBuffer", "embankment")
NAMES = {1: "Lai Nullah", 2: "Bedarawali Kas", 3: "Tenawali Kas", 4: "Saidpur Kas",
         5: "Saidpur + Tenawali Kas"}


def _metres(x, y, z=None):
    return np.asarray(x) * _MX, np.asarray(y) * _MY


def _load(name):
    with open(name + ".geojson", encoding="utf-8") as f:
        features = json.load(f)["features"]
    geoms = [transform(_metres, shape(ft["geometry"])) for ft in features]
    return geoms, [ft["properties"] for ft in features], STRtree(geoms)


@lru_cache(maxsize=None)
def _layer(name):
    return _load(name)


@lru_cache(maxsize=None)
def _roads():
    with open("../Frontend/mohafizweb/public/data/roads.geojson", encoding="utf-8") as f:
        features = json.load(f)["features"]
    geoms = [transform(_metres, shape(ft["geometry"])) for ft in features]
    return geoms, STRtree(geoms)


# ---------------------------------------------------------------------
# Nullah
# ---------------------------------------------------------------------
def nullah_state(lon, lat, water_level_m):
    """Flow against capacity on the model's channel next to this point, or
    None if the model has no channel within 200 m."""
    d = cm.data()
    dist = np.hypot((d["lon"] - lon) * _MX, (d["lat"] - lat) * _MY)
    near = np.where(dist <= 200)[0]
    if not len(near):
        return None
    close = near[dist[near] <= dist[near].min() + 60]
    cell = int(close[np.argmax(d["area"][close])])   # the main channel, not a gully

    qc, measured = cm.capacity()
    info = {"name": NAMES.get(int(d["group"][cell]), "Unnamed stream"),
            "capacity": float(qc[cell]), "measured": bool(measured[cell])}

    if water_level_m >= cm.RIVER:
        height, code = cm.split_river(water_level_m)
        over = height if cm.river_stage_grid(height, code)[
            _grid_cell(lon, lat)] > 0 else 0.0
        info.update(river=True, over_m=over, flow=None, helps=over > 0)
        return info

    rain_mm, code, remaining = cm.split_level(water_level_m)
    share = 1.0
    if code:
        groups = next(g for c, g in cm.NULLAHS.values() if c == code)
        share = remaining if int(d["group"][cell]) in groups else 1.0
    flow = cm.discharge(rain_mm, d["area"])
    info.update(river=False, flow=float(flow[cell]), capacity=float(qc[cell]) * share,
                blocked_pct=int(round(100 * (1 - share))))
    stage = cm.channel_stage(rain_mm, remaining=cm.remaining_per_cell(code, remaining)
                             if code else 1.0)
    # More room here matters if this spot, or the kilometre below it, spills.
    worst, j, travelled = float(stage[cell]), cell, 0.0
    while d["down"][j] >= 0 and travelled < 1000:
        k = int(d["down"][j])
        travelled += math.hypot((d["lon"][k] - d["lon"][j]) * _MX,
                                (d["lat"][k] - d["lat"][j]) * _MY)
        j = k
        worst = max(worst, float(stage[j]))
    info.update(over_m=float(stage[cell]), helps=worst >= flood_engine.MIN_FLOOD_DEPTH_M)
    return info


def _grid_cell(lon, lat):
    west, south, east, north = flood_engine.get_dem_bounds()
    rows, cols = cm.data()["hand"].shape
    return (min(rows - 1, max(0, int((north - lat) / (north - south) * rows))),
            min(cols - 1, max(0, int((lon - west) / (east - west) * cols))))


def _nullah_text(n):
    basis = "JICA survey" if n["measured"] else "model estimate, not surveyed"
    if n["river"]:
        return (f"{n['name']}: water {n['over_m']:.2f} m above the banks here"
                if n["over_m"] else f"{n['name']}: inside its banks here")
    pct = round(100 * n["flow"] / n["capacity"]) if n["capacity"] else 0
    text = (f"{n['name']}: flow {n['flow']:.0f} m³/s against capacity "
            f"{n['capacity']:.0f} m³/s ({pct}%, {basis})")
    if n.get("blocked_pct"):
        text += f", {n['blocked_pct']}% blocked"
    return text


# ---------------------------------------------------------------------
# Land
# ---------------------------------------------------------------------
def _containing(name, point):
    geoms, props, tree = _layer(name)
    return [props[i] for i in tree.query(point, predicate="intersects")]


def free_radius_m(lon, lat):
    """Distance to the nearest mapped building, road or water body, and which."""
    point = Point(*_metres(lon, lat))
    best, what = 500.0, "nothing mapped"
    for name, label in (("buildings", "a building"), ("water_bodies", "water")):
        geoms, _, tree = _layer(name)
        i = tree.nearest(point)
        if geoms[i].distance(point) < best:
            best, what = geoms[i].distance(point), label
    geoms, tree = _roads()
    i = tree.nearest(point)
    if geoms[i].distance(point) < best:
        best, what = geoms[i].distance(point), "a road"
    return best, what


def corridor_width_m(lon, lat, reach_m=60):
    """Width available for widening: from the nullah line, at right angles to
    it, to the first mapped building or road on each side. None if a side is
    clear for `reach_m`. Unmapped structures make this an upper limit."""
    lines, _, line_tree = _layer("waterways")
    point = Point(*_metres(lon, lat))
    line = lines[line_tree.nearest(point)]
    s = line.project(point)
    a = line.interpolate(max(0.0, s - 10))
    b = line.interpolate(min(line.length, s + 10))
    at = line.interpolate(s)
    length = math.hypot(b.x - a.x, b.y - a.y)
    if not length or at.distance(point) > 50:
        return None
    nx, ny = -(b.y - a.y) / length, (b.x - a.x) / length
    sides = []
    for sign in (1, -1):
        ray = LineString([(at.x, at.y), (at.x + sign * nx * reach_m, at.y + sign * ny * reach_m)])
        hits = []
        for geoms, tree in ((_layer("buildings")[0], _layer("buildings")[2]), _roads()):
            for i in tree.query(ray, predicate="intersects"):
                hits.append(at.distance(ray.intersection(geoms[i])))
        if not hits:
            return None
        sides.append(min(hits))
    return sum(sides)


def land_use(lon, lat):
    """(kind, text). kind: blocked | institution | wooded | public | unknown."""
    point = Point(*_metres(lon, lat))
    city = "CDA (Islamabad)" if lat > cm.ISLAMABAD_SOUTH_LAT else "RDA (Rawalpindi)"
    for p in _containing("facilities", point) + _containing("buildings", point):
        if p.get("military") or p.get("landuse") == "military":
            return "blocked", "Military land"
        if p.get("amenity"):
            what = p.get("name") or p["amenity"].replace("_", " ")
            return "institution", f"Inside the grounds of {what}: needs that institution's permission"
    for p in _containing("greenery", point):
        what = p.get("name") or (p.get("leisure") or p.get("landuse") or p.get("natural")
                                 or "green space").replace("_", " ")
        if p.get("access") == "private":
            return "blocked", f"Private land ({what})"
        if p.get("natural") == "wood" or p.get("landuse") == "forest":
            return "wooded", f"Already wooded ({what})"
        owner = p.get("operator:type")
        if owner in ("public", "government"):
            return "public", f"{what}: mapped as {owner} land"
        if p.get("leisure") in ("park", "garden", "playground", "nature_reserve"):
            return "public", f"{what}: mapped as a public park or garden"
        return "unknown", f"{what}: green space, owner not mapped. Confirm with {city}"
    return "unknown", f"Open land, owner not mapped. Confirm with {city}"


def _flood_within(lon, lat, water_level_m, radius_m):
    """Is there flood water within radius_m (ground distance) of this point?"""
    hand, _ = flood_engine.load_dem()
    row, col = _grid_cell(lon, lat)
    k = int(radius_m // 25) + 2
    r0, c0 = max(0, row - k), max(0, col - k)
    window = (slice(r0, row + k + 1), slice(c0, col + k + 1))
    rr, cc = np.nonzero(hand[window] <= flood_engine.flood_limit(water_level_m)[window])
    if not len(rr):
        return False
    west, south, east, north = flood_engine.get_dem_bounds()
    rows, cols = hand.shape
    dy = (north - (rr + r0 + 0.5) / rows * (north - south) - lat) * _MY
    dx = (west + (cc + c0 + 0.5) / cols * (east - west) - lon) * _MX
    return bool((np.hypot(dx, dy) <= radius_m).any())


# Every measure and response action has to be where the flood is: in the
# water, or on dry ground this close to it (shelters and posts must be dry).
FLOOD_REACH_M = 300


def near_flood(lon, lat, water_level_m):
    return _flood_within(lon, lat, water_level_m, FLOOD_REACH_M)


# ---------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------
def check(action, lon, lat, water_level_m):
    """{ok, reason, facts}. `facts` is what was measured, for the planner."""
    facts, reason, room, max_width = [], None, None, None

    if action in NULLAH_ACTIONS:
        n = nullah_state(lon, lat, water_level_m)
        if n is None:
            facts.append("No modelled nullah within 200 m: capacity not checked")
        else:
            facts.append(_nullah_text(n))
            if action in ("desilt", "clearDrains", "widenChannel") and not n["helps"]:
                reason = (f"Not needed here. {_nullah_text(n)}"
                          + ("" if n["river"] else ": the storm fits, here and for 1 km downstream"))
            elif action != "embankment" and n["helps"] and n["over_m"] < flood_engine.MIN_FLOOD_DEPTH_M:
                facts.append("Fits here, but spills within 1 km downstream")
            if action == "embankment" and not n["helps"]:
                reason = f"Not needed here. {_nullah_text(n)}: it does not spill"

    if action == "widenChannel":
        max_width = corridor_width_m(lon, lat)
        facts.append(f"Widest possible here: about {max_width:.0f} m (space between the "
                     "mapped buildings/roads on both banks)" if max_width is not None else
                     "No building or road mapped within 60 m on at least one bank: "
                     "width limit not known, survey the site")
        if n and not n["river"] and n["flow"] > n["capacity"]:
            extra = 100 * (n["flow"] / n["capacity"] - 1)
            facts.append(f"To carry this storm the channel needs roughly {extra:.0f}% more width")
    if action == "desilt":
        facts.append("How deep the silt is cannot be read from any map: take the depth from a "
                     "site survey. Desilting can only restore the original bed")

    if action in LAND_ACTIONS:
        kind, text = land_use(lon, lat)
        room, what = free_radius_m(lon, lat)
        facts.append(text)
        if what != "nothing mapped":
            facts.append(f"{room:.0f} m of free space to the nearest mapped obstacle ({what})")
        if kind == "blocked":
            reason = reason or f"Cannot be placed here: {text.lower()}"
        if action == "greenBuffer" and kind == "wooded":
            reason = reason or f"{text}: planting adds nothing"
        if action == "retentionPond":
            if kind == "institution":
                reason = reason or text
            facts.append(f"Room for a pond of up to about {math.pi * room * room:,.0f} m²")

    if not near_flood(lon, lat, water_level_m):
        reason = (f"No flood within {FLOOD_REACH_M} m of this spot. Place it in the "
                  "flooded (blue) area or next to it")

    return {"ok": reason is None, "reason": reason, "facts": facts, "room_m": room,
            "max_width_m": max_width}
