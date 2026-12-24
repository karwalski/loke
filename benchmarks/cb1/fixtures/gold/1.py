import csv
with open("sales.csv", newline="") as fh:
    total = sum(int(r["units"]) for r in csv.DictReader(fh))
print(f"@total_units[{total}]")
