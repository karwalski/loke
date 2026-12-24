import csv
import statistics
with open("visits.csv", newline="") as fh:
    rows = list(csv.DictReader(fh))
v = [float(r["visitors"]) for r in rows]
w = [float(r["returning"]) for r in rows]
print(f"@r[{statistics.correlation(v, w):.2f}]")
