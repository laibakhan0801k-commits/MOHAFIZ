"""
AI "free hand" plan: the AI chooses which nullahs to work on, with which tool,
how big and how much of each one. The flood model tests every choice, the AI
sees the result and improves, and the best round is kept. The AI never states
an impact itself. Sites must pass the same land checks as a manual click.
"""
import json
import logging
import time

import numpy as np

import ai_llm
import channel_model as cm
import flood_engine
import site_check

logger = logging.getLogger(__name__)

ROUNDS = 3
TIME_BUDGET_S = 90
REACH_M = 500          # longest section the manual tools accept
# tool -> (parameter name, smallest, largest)
TOOLS = {"desilt": ("depthToRemove", 0.5, 2.0), "widenChannel": ("newWidth", 12.0, 45.0)}


def _reaches(water_level_m):
    """{nullah name: [(lon, lat)]}, one point per REACH_M of spilling channel."""
    d = cm.data()
    rain_mm, code, remaining = cm.split_level(water_level_m)
    share = cm.remaining_per_cell(code, remaining) if code else 1.0
    stage = cm.channel_stage(rain_mm, remaining=share)
    out = {}
    wet = np.where(stage > 0)[0]
    for i in wet[np.argsort(-stage[wet])]:
        name = site_check.NAMES.get(int(d["group"][i]))
        if not name:
            continue
        lon, lat = float(d["lon"][i]), float(d["lat"][i])
        kept = out.setdefault(name, [])
        if all(((lon - a) * 92600) ** 2 + ((lat - b) * 111320) ** 2 > REACH_M ** 2 for a, b in kept):
            kept.append((lon, lat))
    return out


def _validate(parsed):
    if not isinstance(parsed, dict) or not isinstance(parsed.get("works"), list) or not parsed["works"]:
        raise ValueError("'works' must be a non-empty list")


def _build(works, reaches, water_level_m, checked):
    """AI choices -> map actions, keeping only places that pass the land check."""
    actions, summary, used, blocked = [], [], set(), 0
    for w in works:
        name, tool = w.get("nullah"), w.get("tool")
        if name not in reaches or tool not in TOOLS or (name, tool) in used:
            continue
        used.add((name, tool))
        key, low, high = TOOLS[tool]
        try:
            size = min(high, max(low, float(w.get("size"))))
            share = min(100.0, max(0.0, float(w.get("share_percent", 100))))
        except (TypeError, ValueError):
            continue
        wanted = reaches[name][:int(round(len(reaches[name]) * share / 100))]
        placed = 0
        for lon, lat in wanted:
            if (tool, lon, lat) not in checked:
                checked[(tool, lon, lat)] = site_check.check(tool, lon, lat, water_level_m)["ok"]
            if not checked[(tool, lon, lat)]:
                blocked += 1
                continue
            actions.append({"uid": len(actions), "type": tool, "lon": lon, "lat": lat,
                            "params": {key: size, "length": REACH_M}})
            placed += 1
        if placed:
            summary.append({"nullah": name, "tool": tool, "size": size, "km": round(placed * REACH_M / 1000, 1)})
    return actions, summary, blocked


def _as_proposal(a):
    p = a["params"]
    params = ({"new_width_m": p["newWidth"], "section_length_m": p["length"]}
              if a["type"] == "widenChannel" else p)
    out = {"action_type": a["type"], "location": {"lon": a["lon"], "lat": a["lat"]}, "parameters": params,
           "real_impact": {}}
    if a["type"] == "desilt":
        out["toolParams"] = p
    return out


def free_plan(cause_type, water_level_m, simulate):
    """Best of ROUNDS plans, or None. `simulate` is main._run_prevention_sim."""
    if water_level_m >= cm.RIVER:
        return None          # channel works do not change a chosen river height
    deadline = time.time() + TIME_BUDGET_S
    reaches = _reaches(water_level_m)
    if not reaches:
        return None
    elevation, _ = flood_engine.load_dem()
    bounds = flood_engine.get_dem_bounds()
    nullahs = [{"nullah": n, "flooding_km": round(len(p) * REACH_M / 1000, 1)} for n, p in reaches.items()]
    checked, history, best = {}, [], None

    for round_no in range(ROUNDS):
        if round_no and time.time() > deadline:
            break
        prompt = f"""You are a flood engineer with a free hand to cut flooding in the
Lai Nullah basin. Cause: {cause_type}. A flood model will test your plan.
Spilling nullahs: {json.dumps(nullahs)}
Tools: "desilt" (size = metres of silt removed, 0.5 to 2.0) and "widenChannel"
(size = new width in metres, 12 to 45). share_percent = how much of that
nullah's flooding length to work on (0 to 100). You may use both tools on one
nullah. Results of your earlier plans: {json.dumps(history)}
Improve on them: aim for the largest flooded area saved.

Return ONLY this JSON shape:
{{"works": [{{"nullah": "name", "tool": "desilt", "size": 1.5, "share_percent": 100}}], "reasoning": "one sentence"}}"""
        try:
            answer = ai_llm.call_llm_json(prompt, validate_fn=_validate, max_retries=1, deadline=deadline)
        except Exception as ex:
            logger.warning("free plan round %d failed: %s: %s", round_no + 1, type(ex).__name__, ex)
            break
        actions, summary, blocked = _build(answer["works"], reaches, water_level_m, checked)
        if not actions:
            history.append({"works": answer["works"], "result": "no place passed the land checks"})
            continue
        before, after = simulate(cause_type, {}, actions, elevation, bounds,
                                 direct_water_level_m=water_level_m)[:2]
        saved = after["pixels_saved"] / before["flooded_pixels"] * 100 if before["flooded_pixels"] else 0
        history.append({"works": summary, "flooded_area_saved_percent": round(saved, 1),
                        "sections_blocked_by_land_checks": blocked})
        if best is None or saved > best["saved_percent"]:
            km2 = flood_engine.PIXEL_AREA_M2 / 1e6
            best = {
                "round": round_no + 1, "saved_percent": round(saved, 1),
                "flooded_km2_before": round(before["flooded_pixels"] * km2, 2),
                "flooded_km2_after": round(after["flooded_pixels"] * km2, 2),
                "buildings_before": before["buildings_affected"], "buildings_after": after["buildings_affected"],
                "roads_before": before["roads_cut"], "roads_after": after["roads_cut"],
                "works": summary, "blocked_sections": blocked,
                "reasoning": str(answer.get("reasoning") or "")[:240],
                "places": [_as_proposal(a) for a in actions],
            }
    if best:
        best["rounds_tried"] = [h.get("flooded_area_saved_percent", 0) for h in history]
    return best
