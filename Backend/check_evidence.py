"""Replays the rainfall events in data/flood_evidence.csv through the flood
model. It is a plausibility check, NOT an accuracy score: the evidence has no
observed depths or flooded locations inside the map.
Run from Backend/:  python check_evidence.py"""
import csv
import channel_model as cm
import flood_engine as fe


def run(mm, hours):
    stage = min(fe.MAX_LEVEL_MM, cm.storm_level(mm, hours))
    _, stats = fe.compute_flood_extent(stage)
    return stage, stats["flooded_percent"], fe.count_affected_buildings(stage)


print(f"{'case':28s} {'rain mm':>8s} {'storm mm':>8s} {'map %':>6s} {'buildings':>9s}")
with open("data/flood_evidence.csv", encoding="utf-8") as f:
    cases = [(r["date"] + " (flood)", float(r["rain_mm"]), float(r["duration_hr"] or 24))
             for r in csv.DictReader(f) if r["rain_mm"]]
cases += [(f"ordinary day {mm} mm", mm, 24) for mm in (5, 16, 30)]
for name, mm, hours in cases:
    s, p, b = run(mm, hours)
    print(f"{name:28s} {mm:8.1f} {s:8.2f} {p:6.1f} {b:9d}")
