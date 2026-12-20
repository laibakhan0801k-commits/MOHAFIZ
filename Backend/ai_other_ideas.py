"""
"Other ideas" from the AI planner: solutions beyond the map tools.

The AI only names an idea and says what it does to water. The flood model then
tests it with the SAME simulation as the plan, using the fixed sizes below
(ASSUMPTIONS, shown on screen). Ideas that do not change water (alerts and the
like) get no number. A failure here returns [] so it never breaks the plan.
"""
import json
import logging
import re
import time

import ai_candidates
import ai_llm
import ai_proposer
import channel_model
import flood_engine
import prevention_validation
import road_flooding
import site_check

logger = logging.getLogger(__name__)

MAX_IDEAS = 4
# Its own small time allowance: the planner may have used up the request's.
TIME_BUDGET_S = 40

# The "Other" options of the planning screen (PlanWorkspace.js CUSTOM_ACTIONS).
SCREEN_OTHER_OPTIONS = {
    "prevention": ["Raise road level", "Flood-proof road", "Build drainage channel", "Build flood barrier"],
    "response": [],
}

PLACES_PER_IDEA = 3
RUNOFF_SHARE = 0.05
# effect -> (map tool it behaves like, its size, the wording shown to the user)
EFFECTS = {
    "barrier": ("embankment", {"length_m": 100, "height": 1.5},
                "3 barriers, 100 m long and 1.5 m high"),
    "channel": ("desilt", {"depthToRemove": 1.0, "length": 200},
                "nullah 1 m deeper over 200 m at 3 places"),
    "storage": ("retentionPond", {"area_m2": 10000, "depth_m": 3},
                "3 storage ponds, 10,000 m2 and 3 m deep"),
}


def _place(action_type, params, zones, water_level_m):
    """Up to PLACES_PER_IDEA spots that pass the same rules as a manual click."""
    waterways = flood_engine.load_waterways()
    buildings = flood_engine.load_buildings()
    roads = prevention_validation.load_roads_geojson()
    water_bodies = prevention_validation.load_water_bodies_geojson()
    elevation, _ = flood_engine.load_dem()
    bounds = flood_engine.get_dem_bounds()
    actions, deadline = [], time.time() + 30
    for zone in zones:
        if not zone.get("bbox"):
            continue
        points = ai_candidates.generate_candidate_points(action_type, zone["bbox"], waterways, buildings)
        points = [c for c in points if site_check.near_flood(c["lon"], c["lat"], water_level_m)]
        # Same ordering as the planner: spots protecting the most buildings first.
        for c in ai_proposer._rank_by_protection(points, action_type, elevation, bounds, water_level_m):
            if len(actions) >= PLACES_PER_IDEA or time.time() > deadline:
                return actions
            ok, _ = ai_proposer._validate_candidate_action(
                action_type, c, params, waterways, buildings, roads, water_bodies)
            if not ok or any(prevention_validation.distance_m(c["lon"], c["lat"], o["lon"], o["lat"]) < 150
                             for o in actions):
                continue
            action = {"uid": len(actions), "type": action_type, "lon": c["lon"], "lat": c["lat"], "params": params}
            if action_type == "embankment":
                line = prevention_validation.build_embankment_line(c["lon"], c["lat"], params["length_m"], waterways)
                if line is None:
                    continue
                action["line_coords"] = line
            actions.append(action)
    return actions


def _numbers(flooded_m2, area_m2, b_before, b_after, r_before, r_after):
    # flooded_m2: the area under water now, so savings are read against it.
    return {"flooded_m2": round(flooded_m2), "area_saved_m2": round(area_m2), "buildings_before": b_before, "buildings_after": min(b_after, b_before),
            "roads_before": r_before, "roads_after": min(r_after, r_before)}


def _less_runoff(water_level_m):
    elevation, _ = flood_engine.load_dem()
    bounds = flood_engine.get_dem_bounds()
    rain_mm = channel_model.split_level(water_level_m)[0]
    after_level = water_level_m - rain_mm * RUNOFF_SHARE
    masks, buildings, roads = [], [], []
    for level in (water_level_m, after_level):
        masks.append(flood_engine.compute_flood_extent_on_array(elevation, level)[1]["flooded_pixels"])
        buildings.append(flood_engine.count_affected_buildings_on_array(elevation, bounds, level))
        roads.append(road_flooding.get_flooded_roads_on_array(level, elevation, bounds)["flooded_edge_count"])
    return _numbers(masks[0] * flood_engine.PIXEL_AREA_M2,
                    max(0, masks[0] - masks[1]) * flood_engine.PIXEL_AREA_M2, *buildings, *roads)


def _as_proposal(action):
    """Same shape as a planner proposal, so the screen can add it to the plan."""
    params = action["params"]
    out = {"action_type": action["type"], "location": {"lon": action["lon"], "lat": action["lat"]},
           "parameters": params, "real_impact": {"line_coords": action.get("line_coords")}}
    if action["type"] == "desilt":
        out["toolParams"] = params
    return out


def test_idea(effect, zones, water_level_m, cause_type, simulate):
    """(numbers, assumption text, places), or (None, why not, []).
    `simulate` is main._run_prevention_sim, passed in to avoid a circular import."""
    if effect == "less_runoff" and water_level_m < channel_model.RIVER:
        return _less_runoff(water_level_m), (f"IF it cut rain water by {round(RUNOFF_SHARE * 100)}% over the whole basin. "
                                            "This needs very wide use; a few buildings would give far less."), []
    if effect not in EFFECTS:
        return None, "It does not change the water in this model, so no impact number.", []
    action_type, params, assumed = EFFECTS[effect]
    actions = _place(action_type, params, zones, water_level_m)
    if not actions:
        return None, "No suitable place found for it in the flooded zones.", []
    elevation, _ = flood_engine.load_dem()
    before, after = simulate(cause_type, {}, actions, elevation, flood_engine.get_dem_bounds(),
                             direct_water_level_m=water_level_m)[:2]
    if len(actions) < PLACES_PER_IDEA:
        assumed += f" (only {len(actions)} suitable place(s) found)"
    return _numbers(before["flooded_pixels"] * flood_engine.PIXEL_AREA_M2, after["area_saved_m2"], before["buildings_affected"], after["buildings_affected"],
                    before["roads_cut"], after["roads_cut"]), assumed, [_as_proposal(x) for x in actions]


def _validate(parsed):
    if not isinstance(parsed, dict) or not isinstance(parsed.get("ideas"), list):
        raise ValueError("'ideas' must be a list")


def _clean(value):
    text = " ".join(str(value or "").split())[:240]
    # Any percentage would be a guess, so drop the whole line.
    return "" if re.search(r"\d\s*(%|percent)", text, re.I) else text


def suggest_other_ideas(plan_type, cause_type, zones, planned_action_types, water_level_m, simulate):
    zone_lines = [z.get("description") for z in (zones or []) if z.get("description")]
    other = SCREEN_OTHER_OPTIONS.get(plan_type) or []
    other_note = (
        f"The screen also offers these 'Other' options; use any that suit: {json.dumps(other)}."
        if other else ""
    )
    stage = "before the flood (prevention)" if plan_type == "prevention" else "during the flood (emergency response)"

    prompt = f"""You advise on {stage} for the Lai Nullah basin, Islamabad and Rawalpindi.
Flood cause: {cause_type}.
Flooded priority zones from the simulation: {json.dumps(zone_lines)}
The plan already uses these tools: {json.dumps(sorted(set(planned_action_types)))}
{other_note}

Suggest up to {MAX_IDEAS} DIFFERENT, practical solutions that are not already in
the plan. Think beyond the screen's tools. Do not give any percentages, costs
or impact figures: our flood model calculates the impact. For each idea set
"effect" to the ONE thing it does to flood water:
"barrier" (holds water back), "channel" (lets the nullah carry more),
"storage" (stores water), "less_runoff" (less rain water reaches the nullah),
or "none" (helps people but does not change the water).

Return ONLY this JSON shape:
{{"ideas": [{{"title": "short name", "where": "which zone or place", "how_it_helps": "one simple sentence", "effect": "barrier"}}]}}"""

    try:
        result = ai_llm.call_llm_json(
            prompt, validate_fn=_validate, max_retries=1, temperature=0.7,
            deadline=time.time() + TIME_BUDGET_S,
        )
    except Exception as ex:
        logger.warning("other ideas unavailable: %s: %s", type(ex).__name__, ex)
        return []

    ideas = []
    for item in result["ideas"]:
        if not isinstance(item, dict):
            continue
        title, how = _clean(item.get("title")), _clean(item.get("how_it_helps"))
        if title and how:
            ideas.append({"title": title, "where": _clean(item.get("where")), "how_it_helps": how,
                          "effect": str(item.get("effect") or "none")})
    ideas = ideas[:MAX_IDEAS]
    for idea in ideas:
        try:
            idea["impact"], idea["note"], idea["places"] = test_idea(
                idea["effect"], zones or [], water_level_m, cause_type, simulate)
        except Exception as ex:
            logger.warning("could not test idea %r: %s: %s", idea["title"], type(ex).__name__, ex)
            idea["impact"], idea["note"], idea["places"] = None, "Could not be tested in this run.", []
    return ideas
