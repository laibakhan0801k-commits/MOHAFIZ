# -*- coding: utf-8 -*-
"""
Compares the model with the JICA flood study of Lai Nullah (Sector A,
Table A.6; inundation deeper than 0.3 m).  python validate.py

Only the 100-year row was used to set DEPTH_COEFF; the other rows are tests.
"""
import numpy as np

import channel_model as cm
from flood_engine import get_dem_bounds

# name, 3-hour rain (mm), channel before 2002?, JICA km2: (total, Islamabad)
CASES = [
    ("2001 flood, old channel", 239, True, (9.23, 1.25)),
    ("2001 rain, improved channel", 239, False, (7.18, 1.18)),
    ("100-year rain (calibration)", 260, False, (7.59, 1.12)),
    ("50-year rain", 216, False, (4.54, 0.65)),
    ("25-year rain", 177, False, (2.59, 0.43)),
]


def flooded_km2(rain_mm, before_2002):
    """(whole Lai basin, Islamabad part) deeper than 0.3 m."""
    d = cm.data()
    _, south, _, north = get_dem_bounds()
    rows = d["hand"].shape[0]
    lat = north - (np.arange(rows) + 0.5) / rows * (north - south)
    in_basin = (d["drain"] >= 0) & d["in_basin"][np.maximum(d["drain"], 0)]
    wet = in_basin & (cm.stage_grid(rain_mm, before_2002=before_2002) - d["hand"] >= 0.3)
    islamabad = wet & (lat > cm.ISLAMABAD_SOUTH_LAT)[:, None]
    return wet.sum() * 795.5 / 1e6, islamabad.sum() * 795.5 / 1e6


if __name__ == "__main__":
    print(f"{'':30s}{'whole basin (km2)':>26s}{'Islamabad part (km2)':>26s}")
    for name, rain, before, jica in CASES:
        model = flooded_km2(rain, before)
        cols = "".join(f"  JICA {j:5.2f} model {m:5.2f}" for j, m in zip(jica, model))
        print(f"{name:30s}{cols}  ({100 * (model[0] / jica[0] - 1):+.0f}%)")
