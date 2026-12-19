"""Adds base_hand_m (height above nearest drainage at the building centroid)
to buildings.geojson. The flood engine and the map both compare this value
against the flood STAGE, so buildings, roads and the flood mask agree.
Run from Backend/:  python scripts/add_building_hand.py <geojson> [<geojson> ...]"""
import json, sys
import numpy as np
sys.path.insert(0, ".")
import flood_engine as fe

hand, _ = fe.load_dem()
bounds = fe.get_dem_bounds()
for path in sys.argv[1:]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    n = 0
    for ft in data["features"]:
        c = fe._building_centroid_lonlat(ft)
        h = None if c is None else fe.sample_elevation_from_array(hand, bounds, c[0], c[1])
        ft["properties"]["base_hand_m"] = None if h is None or np.isnan(h) else round(float(h), 2)
        n += h is not None
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print(path, "updated", n, "of", len(data["features"]))
