# -*- coding: utf-8 -*-
"""
Capacity-based flooding: a channel overflows only when the storm's discharge
is larger than what the channel can carry.

    storm rain (mm in 3 h) -> discharge at Kattarian Bridge (JICA Table R B.5)
    -> scaled to each channel cell by upstream area
    -> above capacity, water height over the banks = k * (Q^0.6 - Qc^0.6)
       (Manning: depth grows with discharge^0.6)
    -> a high main stem backs water up its tributaries.

DEPTH_COEFF is the ONLY calibrated number; it is fitted to JICA's 100-year
flood area on today's channel (see validate.py). This is not a hydrodynamic model: no timing or speed.
"""
import os

import numpy as np

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "channel_model.npz")

DEPTH_COEFF = 0.072      # stage = coeff * discharge^0.6; fitted to the 100-year area
MANNING_EXPONENT = 0.6

# 3-hour basin rainfall (mm, Table R A.5) vs discharge at Kattarian (Table R B.5)
RAIN_MM = [0, 80, 105, 134, 177, 216, 260]
Q_KATTARIAN = [0, 0, 330, 620, 1150, 1660, 2270]
# Channels with no surveyed capacity carry a 100-year storm, i.e. they do not
# spill on their own (only Lai Nullah backs up into them). From the JICA report:
# Islamabad's upper streams had no serious overflow since 1966 (section 1.2.1);
# Rawalpindi's tributaries have adequate banks almost everywhere (section 2.6).
ISLAMABAD_SOUTH_LAT = 33.648      # used only to report Islamabad separately
DESIGN_RAIN_UNMEASURED_MM = 260

# JICA Table R A.5: basin rainfall (mm) of equal rarity for 3, 6, 9, 12 hours,
# for 5, 10, 25, 50, 100 and 200 year storms (first column: no rain).
_DURATIONS_H = [3, 6, 9, 12]
_DEPTHS_MM = [[0, 105, 134, 177, 216, 260, 311],
              [0, 128, 167, 230, 287, 355, 437],
              [0, 146, 194, 272, 346, 435, 542],
              [0, 151, 203, 291, 376, 481, 611]]


def storm_level(total_mm, duration_hr):
    """
    The 3-hour rainfall that is as rare as `total_mm` falling in
    `duration_hr`, so a long storm is compared with other long storms.
    Under 3 hours the total is used as it is; over 12 hours the 12-hour
    column is used (the report has nothing longer).
    """
    hours = min(max(duration_hr, 3), 12)
    depths = [np.interp(hours, _DURATIONS_H, column) for column in zip(*_DEPTHS_MM)]
    levels = _DEPTHS_MM[0]
    if total_mm > depths[-1]:
        slope = (levels[-1] - levels[-2]) / (depths[-1] - depths[-2])
        return float(levels[-1] + slope * (total_mm - depths[-1]))
    return float(np.interp(total_mm, depths, levels))


_data = None


# Rawalpindi tributaries: latitude where each joins Lai Nullah in the DEM,
# named by comparing with JICA Fig. A.1. Their capacity is not measured.
_RAWALPINDI = {6: 33.6250, 7: 33.6178, 8: 33.6086, 9: 33.6017}

# Choices for a blockage: key -> (code, groups blocked)
NULLAHS = {
    "all": (0, ()), "lai": (1, (1,)), "bedarawali": (2, (2,)),
    "tenawali": (3, (3, 5)), "saidpur": (4, (4, 5)), "nikki_lai": (6, (6,)),
    "pir_wadhai": (7, (7,)), "dhok_ratta": (8, (8,)), "chiragh_din": (9, (9,)),
}


def data():
    global _data
    if _data is None:
        with np.load(_PATH) as f:
            loaded = {k: f[k] for k in f.files}
        group, down, lat = loaded["group"].copy(), loaded["down"], loaded["lat"]
        joins = {}
        for i, j in enumerate(down):          # downstream cells come first
            if j < 0 or group[i]:
                continue
            if group[j] == 1:
                for gid, where in _RAWALPINDI.items():
                    if abs(lat[i] - where) < 0.0006 and loaded["area"][i] > 1.5:
                        group[i] = joins[gid] = gid
            elif group[j] in _RAWALPINDI:
                group[i] = group[j]
        assert len(joins) == len(_RAWALPINDI), "tributary join not found"
        loaded["group"] = group
        _data = loaded
    return _data


def scenario_level(rain_mm, nullah, remaining):
    """
    Packs "storm + one blocked nullah" into the single number the app passes
    around: code * 100000 + lost% * 1000 + storm mm.
    """
    code = NULLAHS[nullah][0]
    lost = int(round(100 * (1 - remaining)))
    if not code or not lost:
        return float(rain_mm)
    return code * 100000 + lost * 1000 + round(float(rain_mm), 1)


# River overflow is not a storm: the number passed around is then
# RIVER + nullah code * 100000 + centimetres of water above the banks.
RIVER = 10_000_000


def river_level(height_m, nullah):
    return float(RIVER + NULLAHS[nullah][0] * 100000 + round(height_m * 100))


def split_river(level):
    """(metres above banks, nullah code; 0 = every named nullah)."""
    rest = level - RIVER
    return (rest % 100000) / 100, int(rest // 100000)


def _river_groups(code):
    if not code:
        return tuple(range(1, 10))
    return next(g for c, g in NULLAHS.values() if c == code)


def river_stage_grid(height_m, code):
    """
    The chosen nullah stands `height_m` above its banks along its whole length;
    water backs up its tributaries by the same level, then spreads over the
    terrain. No rain and no discharge are involved.
    """
    d = data()
    stage = np.where(np.isin(d["group"], _river_groups(code)), height_m, 0.0)
    z, down = d["z"], d["down"]
    for i in range(len(stage)):               # cells are ordered downstream first
        j = down[i]
        if j >= 0:
            stage[i] = max(stage[i], stage[j] - (z[i] - z[j]))
    drain = d["drain"]
    return np.where(drain >= 0, stage[np.maximum(drain, 0)], 0.0)


def river_report(height_m, code):
    """Hover information for a river overflow."""
    names = {1: "Lai Nullah", **_KAS_NAMES}
    return {names[g]: {"over_banks_m": round(height_m, 2)} for g in _river_groups(code)}


def split_level(level):
    """(storm mm, code of the blocked nullah or 0, remaining capacity)."""
    code = int(level // 100000)
    lost = int((level % 100000) // 1000)
    return level - code * 100000 - lost * 1000, code, 1 - lost / 100


def remaining_per_cell(code, remaining):
    groups = next(g for c, g in NULLAHS.values() if c == code)
    return np.where(np.isin(data()["group"], groups), remaining, 1.0)


def discharge(rain_mm, area_km2):
    """Peak discharge (m3/s) for a channel draining area_km2."""
    if rain_mm > RAIN_MM[-1]:
        slope = (Q_KATTARIAN[-1] - Q_KATTARIAN[-2]) / (RAIN_MM[-1] - RAIN_MM[-2])
        q = Q_KATTARIAN[-1] + slope * (rain_mm - RAIN_MM[-1])
    else:
        q = float(np.interp(rain_mm, RAIN_MM, Q_KATTARIAN))
    ratio = np.asarray(area_km2, dtype=float) / float(data()["kat_area"])
    # Below Kattarian the flood peak grows more slowly than the area.
    return q * np.where(ratio <= 1, ratio, np.sqrt(ratio))


# Table R B.7, placed by approximate bridge latitude (channel as built today)
_LAI_LAT = [33.590, 33.598, 33.608, 33.625, 33.635, 33.640, 33.645]
_LAI_TODAY = [620, 620, 800, 890, 880, 690, 640]
LAI_BEFORE_2002 = 300.0           # section 1.2.2: under 300 m3/s
_KAS = {2: 730.0, 3: 320.0, 4: 200.0, 5: 520.0}


def capacity(before_2002=False):
    """Capacity (m3/s) of every channel cell and whether it was measured."""
    d = data()
    group = d["group"]
    qc = discharge(DESIGN_RAIN_UNMEASURED_MM, d["area"])
    measured = (group > 0) & (group < 6)
    for gid, value in _KAS.items():
        qc = np.where(group == gid, value, qc)
    lai = LAI_BEFORE_2002 if before_2002 else np.interp(d["lat"], _LAI_LAT, _LAI_TODAY)
    qc = np.where(group == 1, lai, qc)
    return qc, measured


def channel_stage(rain_mm, before_2002=False, depth_coeff=None, capacity_factor=1.0,
                  remaining=1.0):
    """Metres of water above bank-full on every channel cell."""
    d = data()
    k = DEPTH_COEFF if depth_coeff is None else depth_coeff
    qc, _ = capacity(before_2002)
    # A blocked channel is as deep as a clean one carrying flow / remaining.
    q = discharge(rain_mm, d["area"]) / remaining
    # Manning: depth ~ discharge^0.6, so the water above the banks is the depth
    # at this flow minus the depth at bank-full flow.
    stage = k * np.maximum(0.0, q ** MANNING_EXPONENT
                           - (qc * capacity_factor) ** MANNING_EXPONENT)
    z, down = d["z"], d["down"]
    for i in range(len(stage)):               # cells are ordered downstream first
        j = down[i]
        if j >= 0:
            back = stage[j] - (z[i] - z[j])
            if back > stage[i]:
                stage[i] = back
    return stage


def stage_grid(rain_mm, **kwargs):
    """Stage (m above bank-full) seen by every cell of the window."""
    d = data()
    stage = channel_stage(rain_mm, **kwargs)
    drain = d["drain"]
    return np.where(drain >= 0, stage[np.maximum(drain, 0)], 0.0)


_KAS_NAMES = {2: "Bedarawali Kas", 3: "Tenawali Kas", 4: "Saidpur Kas",
              5: "Saidpur + Tenawali Kas", 6: "Nikki Lai", 7: "Pir Wadhai Kas",
              8: "Dhok Ratta Nullah", 9: "Dhok Chiragh Din"}


def blocked_level(level_mm, remaining):
    """
    Storm level that fills clean channels as much as `level_mm` fills channels
    left with `remaining` (0-1) of their capacity. By Manning a blocked channel
    reaches the depth a clean one reaches at Q / remaining, so the rest of the
    app can keep working with a single storm level.
    """
    area = float(data()["kat_area"])          # discharge at Kattarian Bridge
    q = float(discharge(level_mm, area))
    if q <= 0 or remaining >= 1:
        return float(level_mm)
    q /= remaining
    if q > Q_KATTARIAN[-1]:
        slope = (RAIN_MM[-1] - RAIN_MM[-2]) / (Q_KATTARIAN[-1] - Q_KATTARIAN[-2])
        return float(RAIN_MM[-1] + slope * (q - Q_KATTARIAN[-1]))
    return float(np.interp(q, Q_KATTARIAN[1:], RAIN_MM[1:]))


def nullah_flows(level_mm, remaining=1.0, code=0):
    """Peak flow against capacity for each named nullah (Lai at its tightest).
    With blocked drains, `level_mm` is the blocked_level() value."""
    rain_mm = level_mm
    d = data()
    qc, _ = capacity()
    q = discharge(rain_mm, d["area"])
    share = np.full(len(qc), float(remaining))
    if code:                                  # only one nullah is blocked
        share = remaining_per_cell(code, remaining)
    out = {}
    for gid, name in [(1, "Lai Nullah")] + list(_KAS_NAMES.items()):
        cells = np.where(d["group"] == gid)[0]
        if gid == 1:                      # within the mapped window
            cells = cells[d["lat"][cells] > 33.59]
        else:                             # the lowest, surveyed end
            cells = cells[np.argsort(d["area"][cells])][-20:]
        i = cells[np.argmax(q[cells] / qc[cells])]
        # With all nullahs blocked q is the equivalent (bigger) flow.
        flow = float(q[i]) * (1.0 if code else float(share[i]))
        out[name] = {"flow": int(round(flow)),
                     "capacity": int(round(float(qc[i] * share[i]))),
                     "blocked_percent": int(round(100 * (1 - share[i])))}
    return out
