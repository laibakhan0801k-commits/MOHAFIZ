"""Runs every row of data/synthetic_scenarios_500.csv through the physics model
and writes data/scenario_results.csv.

The file is almost entirely SYNTHETIC, so this is a stress test of the model's
behaviour. It is NOT an accuracy score and nothing here is used to tune it.
Only rain_mm drives the run; water_level_ft has no stated datum and is ignored.
Run from Backend/:  python run_scenarios.py"""
import csv
import statistics
import flood_engine as fe

cache = {}


def run(mm):
    if mm not in cache:
        if fe.rainfall_severity(mm, 1) <= 0:  # same gate the app applies
            cache[mm] = (0.0, 0.0, 0)
        else:
            stage = fe.rainfall_to_water_level(mm)
            _, s = fe.compute_flood_extent(stage)
            cache[mm] = (round(stage, 2), s["flooded_percent"],
                         fe.count_affected_buildings(stage))
    return cache[mm]


with open("data/synthetic_scenarios_500.csv", encoding="utf-8-sig") as f:
    rows = [r for r in csv.DictReader(f) if r["rain_mm"]]
out = []
for r in rows:
    stage, pct, bldg = run(float(r["rain_mm"]))
    out.append({"date": r["date"], "rain_mm": r["rain_mm"], "data_type": r["data_type"],
                "file_label": r["flood_occurred"], "model_stage_m": stage,
                "model_flooded_pct": pct, "model_buildings": bldg})
with open("data/scenario_results.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)

print("rows run:", len(out))
for label, name in (("0.0", "file says no flood"), ("1.0", "file says flood")):
    g = [o for o in out if o["file_label"] == label]
    wet = sum(o["model_stage_m"] > 0 for o in g)
    print(f"{name:20s} rows={len(g)}  model shows water in {wet}  "
          f"median stage {statistics.median(o['model_stage_m'] for o in g):.2f} m")
