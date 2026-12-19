# -*- coding: utf-8 -*-
"""
Rebuilds the map layers for the window in build_channel_model.WINDOW from
layers already in git (no downloading), then tags buildings with the storm that
floods them and waterways with their nullah.

    python scripts/build_area_layers.py full_basin_roads.graphml

Run from Backend/, after build_channel_model.py.
"""
import json
import os
import subprocess
import sys

import numpy as np
import osmnx as ox

sys.path.insert(0, os.getcwd())
import channel_model as cm
import flood_engine
from build_channel_model import WINDOW

PUBLIC = "../Frontend/mohafizweb/public/data"
SOURCES = ["hand-flood-model", "lai-nullah-area"]
NAMES = {1: "Lai Nullah", 2: "Bedarawali Kas", 3: "Tenawali Kas", 4: "Saidpur Kas",
         5: "Saidpur + Tenawali Kas", 6: "Nikki Lai", 7: "Pir Wadhai Kas",
         8: "Dhok Ratta Nullah", 9: "Dhok Chiragh Din"}


def git_json(ref, path):
    return json.loads(subprocess.check_output(["git", "show", f"{ref}:{path}"]).decode("utf-8-sig"))


def points(g):
    c = g["coordinates"]
    while isinstance(c[0][0] if isinstance(c[0], list) else 0, list):
        c = [p for part in c for p in part]
    return c if isinstance(c[0], list) else [c]


def centre(feature):
    p = np.array(points(feature["geometry"]), dtype=float)
    return p[:, 0].mean(), p[:, 1].mean()


def merge(name):
    seen, features = set(), []
    for ref in SOURCES:
        for f in git_json(ref, f"Backend/{name}.geojson")["features"]:
            key = f.get("id") or f["properties"].get("id") or json.dumps(f["geometry"])
            if key in seen:
                continue
            p = np.array(points(f["geometry"]), dtype=float)
            w, s, e, n = WINDOW
            if ((p[:, 0] >= w) & (p[:, 0] <= e) & (p[:, 1] >= s) & (p[:, 1] <= n)).any():
                seen.add(key)
                features.append(f)
    return {"type": "FeatureCollection", "features": features}


def write(name, data):
    for path in (f"{name}.geojson", f"{PUBLIC}/{name}.geojson"):
        with open(path, "w", encoding="utf-8") as out:
            json.dump(data, out)
    print(name, len(data["features"]))


def tag_buildings(data):
    """base_flood_mm = smallest 3-hour storm that floods this building."""
    hand, _ = flood_engine.load_dem()
    bounds = flood_engine.get_dem_bounds()
    levels = list(range(105, 331, 5)) + list(range(340, 701, 20))
    grids = [cm.stage_grid(mm) - flood_engine.MIN_FLOOD_DEPTH_M for mm in levels]
    for f in data["features"]:
        lon, lat = centre(f)
        f["properties"].pop("base_hand_m", None)
        f["properties"].pop("base_flood_mm", None)
        h = flood_engine.sample_elevation_from_array(hand, bounds, lon, lat)
        for mm, grid in zip(levels, grids):
            if h <= flood_engine.sample_elevation_from_array(grid, bounds, lon, lat):
                f["properties"]["base_flood_mm"] = mm
                break


def tag_waterways(data):
    d = cm.data()
    named = d["group"] > 0
    lon, lat, group = d["lon"][named], d["lat"][named], d["group"][named]
    for f in data["features"]:
        f["properties"].pop("nullah", None)
        hits = []
        for x, y in points(f["geometry"]):
            dist = np.hypot((lon - x) * 92600, (lat - y) * 111320)
            i = int(np.argmin(dist))
            hits.append(int(group[i]) if dist[i] < 90 else 0)
        best = max(set(hits), key=hits.count)
        if best:
            f["properties"]["nullah"] = NAMES[best]


def main(roads_path):
    for name in ("waterways", "water_bodies", "greenery", "facilities", "buildings"):
        data = merge(name)
        if name == "buildings":
            tag_buildings(data)
        if name == "waterways":
            # The planner snaps clicks to this layer and only understands lines.
            data["features"] = [f for f in data["features"]
                                if f["geometry"]["type"] == "LineString"]
            tag_waterways(data)
        write(name, data)
    G = ox.truncate.truncate_graph_bbox(ox.load_graphml(roads_path), WINDOW)
    ox.save_graphml(G, "roads.graphml")
    print("roads", len(G.nodes), "nodes", len(G.edges), "edges")


if __name__ == "__main__":
    main(sys.argv[1])
