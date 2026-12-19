"""Replays the rainfall events in data/flood_evidence.csv through the flood
model. It is a plausibility check, NOT an accuracy score: the evidence has no
observed depths or flooded locations inside the map.
Run from Backend/:  python check_evidence.py"""
import csv
import flood_engine as fe


def run(mm):
    # Same gate the app applies: no flooding at or below the rain threshold.
    if fe.rainfall_severity(mm, 1) <= 0:
        return 0.0, 0.0, 0
    stage = fe.rainfall_to_water_level(mm)
    _, stats = fe.compute_flood_extent(stage)
    return stage, stats["flooded_percent"], fe.count_affected_buildings(stage)


print(f"{'case':28s} {'rain mm':>8s} {'stage m':>8s} {'map %':>6s} {'buildings':>9s}")
with open("data/flood_evidence.csv", encoding="utf-8") as f:
    cases = [(r["date"] + " (flood)", float(r["rain_mm"]))
             for r in csv.DictReader(f) if r["rain_mm"]]
cases += [(f"ordinary day {mm} mm", mm) for mm in (5, 16, 30)]
for name, mm in cases:
    s, p, b = run(mm)
    print(f"{name:28s} {mm:8.1f} {s:8.2f} {p:6.1f} {b:9d}")
