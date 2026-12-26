#!/usr/bin/env python3
"""The rule of the paper on SpaceX's close divided by the S&P 500's close of the same day.

    python3 against_index.py fredgraph.csv

The index belongs to its publisher, so this package does not hold it. Save the file yourself from
https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500 (Federal Reserve Bank of St. Louis). The program compares what
it finds with index_grades.csv. It needs Python 3 only, and no network.

AI disclosure: the research was directed by the author; this program was written with AI assistance
(Claude Opus 5.6, Anthropic).
NMAI Research, CC BY 4.0.
"""
import csv
import sys
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


if len(sys.argv) < 2:
    sys.exit(__doc__)
share = {r["session"]: Fraction(r["exchange_close"]) for r in read(HERE / "spcx_closes.csv")}
index = {r["observation_date"]: Fraction(r["SP500"]) for r in read(sys.argv[1]) if r["SP500"] not in ("", ".")}
days = sorted(share)
missing = [d for d in days if d not in index]
if missing:
    sys.exit("the file has no index level for " + ", ".join(missing))
ratio = [share[d] / index[d] for d in days]
kinds = {r["session"]: r["kind"] for r in read(HERE / "ordinary_days.csv")}
found = []
for i in range(1, len(days) - 11):
    before, after, later = ratio[i - 1], ratio[i + 1], ratio[i + 2:i + 12]
    result = "no fall" if after >= before else "fall, recovered" if max(later) >= before else "fall, not recovered"
    found.append({"session": days[i], "kind": kinds[days[i]], "result": result})
if len(sys.argv) > 2:      # the maker's way to write the file
    with open(sys.argv[2], "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ("session", "kind", "result"), lineterminator="\n")
        w.writeheader()
        w.writerows(found)
for kind in ("release day", "ordinary day"):
    of_kind = [r for r in found if r["kind"] == kind]
    lasting = [r["session"] for r in of_kind if r["result"] == "fall, not recovered"]
    print(f"{kind}s: {len(of_kind)}, with a lasting fall against the S&P 500: {len(lasting)} ({', '.join(lasting)})")
kept = read(HERE / "index_grades.csv") if (HERE / "index_grades.csv").exists() else found
different = [a["session"] for a, b in zip(found, kept) if a != b]
if different or len(found) != len(kept):
    sys.exit("DIFFERENT from index_grades.csv: " + ", ".join(different))
print("all agree with index_grades.csv")
