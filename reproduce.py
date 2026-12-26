#!/usr/bin/env python3
"""Make every table and every computed figure of the paper from the data files beside this program, and compare them
with the paper. It needs Python 3 only, and no network.

    python3 reproduce.py

It ends with "all agree" and exit code 0, or it names what differs and ends with exit code 1.

AI disclosure: the research was directed by the author; this program was written with AI assistance
(Claude Opus 5.6, Anthropic).
NMAI Research, CC BY 4.0.
"""
import csv
import datetime as dt
import re
import sys
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAPER = HERE / "ipo_marks_ledger_v3.md"
NONE, BACK, LASTING = "no fall", "fall, recovered", "fall, not recovered"
problems = []


def read(name):
    with (HERE / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def rounded(x, places="0.1"):
    return Decimal(x).quantize(Decimal(places), ROUND_HALF_EVEN)


def change(a, b):
    return (Decimal(b) - Decimal(a)) / Decimal(a) * 100


def shares(n):
    n = Decimal(n)
    return f"{n / 10**9:.1f} billion" if n >= 10**9 else f"{n / 10**6:.1f} million"


def day(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {d:%B}"


def check(what, found, expected):
    if found != expected:
        problems.append(f"{what}: {found} is not {expected}")


# The closes. The exchange's figure is the one that counts; the second source is there to check it.
rows = read("spcx_closes.csv")
days = [r["session"] for r in rows]
close = {r["session"]: Decimal(r["exchange_close"]) for r in rows}
text = {r["session"]: r["exchange_close"] for r in rows}
second = {r["session"]: Decimal(r["second_source_close"]) for r in rows if r["second_source_close"]}
steps = read("release_days.csv")
graded = [r for r in steps if r["state"] == "graded"]
release = [r["release_day"] for r in graded]


def rule(d):
    """The rule of the paper for one day: the close before, the close after, and the ten closes that follow."""
    i = days.index(d)
    before, after, later = days[i - 1], days[i + 1], days[i + 2:i + 12]
    if close[after] >= close[before]:
        return NONE, [before, after]
    back = [x for x in later if close[x] >= close[before]]
    if back:
        both = [x for x in back if second.get(x) == close[x]]
        return BACK, [before, after, (both or back)[0]]
    return LASTING, [before, after, *later]


print("1. The release days\n")
records = {r["release_day"]: r for r in read("nine_grades.csv")}
check("release days in the two files", sorted(records), sorted(release))
words = {NONE: "No fall", BACK: "Fell, came back", LASTING: "Fell, did not come back"}
head = ("Release day, 2026", "Shares, up to", "Close before", "Close after", "Change", "Highest close in the next ten trading days", "Result")
table, outcome = [], {}
for r in graded:
    d = r["release_day"]
    i = days.index(d)
    before, after, later = days[i - 1], days[i + 1], days[i + 2:i + 12]
    result, deciding = rule(d)
    outcome[d] = result
    top = max(later, key=lambda x: (close[x], [-ord(c) for c in x]))
    table.append((day(d), shares(r["up_to_shares"]), text[before], text[after], f"{rounded(change(close[before], close[after])):+}%",
                  f"{text[top]} on {day(top)}", words[result]))
    check(f"result of {d}, against the grading program", result, records[d]["outcome"])
    evidence = "corroborated" if all(second.get(x) == close[x] for x in deciding) else "single-source"
    check(f"evidence of {d}, against the grading program", evidence, records[d]["evidence"])
for line in (head, *table):
    print(" | ".join(line))
count = {o: sum(x == o for x in outcome.values()) for o in (NONE, BACK, LASTING)}

early = read("before_the_first_release.csv")
offer_price = Decimal(next(r["exchange"] for r in early if r["kind"] == "offer price"))
first_closes = [r for r in early if r["kind"] == "close"]
check("the closes before the first release, in the two sources", [r["exchange"] for r in first_closes[1:]], [r["second_source"] for r in first_closes[1:]])
check("the last day before the first release", first_closes[-1]["date"], days[days.index(release[0]) - 1])
check("the days that stand in both files", [r["exchange"] for r in first_closes if r["date"] in text], [text[d] for d in days if d <= first_closes[-1]["date"]])
under = []
for r in reversed(first_closes):
    if Decimal(r["exchange"]) >= offer_price:
        break
    under.insert(0, r)


def deepest(series):
    """The deepest fall of a row of closes from its highest close before: how much, from which day, to which day."""
    top, worst = series[0], (Decimal(0), series[0], series[0])
    for one in series:
        top = one if one[1] > top[1] else top
        worst = min(worst, (change(top[1], one[1]), top, one), key=lambda w: w[0])
    return worst


whole = [(r["date"], Decimal(r["exchange"])) for r in first_closes if r["date"] not in close] + sorted(close.items())
fall, top_day, low_day = deepest(whole)
later_fall, later_top, later_low = deepest([x for x in whole if x[0] >= release[0]])
check("the deepest fall starts from the highest close of all", top_day[1], max(x for _, x in whole))
check("the deepest fall ends on the last day before the first release", low_day[0], first_closes[-1]["date"])
print(f"\nThe deepest fall in {len(whole)} closes: from {top_day[1]} on {day(top_day[0])} to {low_day[1]} on {day(low_day[0])}, {rounded(fall)}%")
print(f"The deepest since the first release: from {later_top[1]} on {day(later_top[0])} to {later_low[1]} on {day(later_low[0])}, {rounded(later_fall)}%")
print(f"The last {len(under)} closes before the first release, from {day(under[0]['date'])} on, were below the offer price of {offer_price:.0f} dollars")

print("\n2. The same rule on ordinary days\n")
every = {d: rule(d)[0] for d in days[1:-11]}
ordinary = [d for d in every if d not in release]
per = {o: sum(every[d] == o for d in ordinary) for o in (NONE, BACK, LASTING)}
hits = [d for d in ordinary if every[d] == LASTING]


def inside(d):
    i = days.index(d)
    return any(days[i - 1] <= r <= days[i + 11] for r in release)


groups = []
for d in hits:
    if groups and ordinary.index(d) == ordinary.index(groups[-1][-1]) + 1:
        groups[-1].append(d)
    else:
        groups.append([d])
clear = [d for d in ordinary if not inside(d)]
clear_hits = [d for d in clear if every[d] == LASTING]
chance = 1 - Fraction(comb(len(ordinary) - len(hits), len(release)), comb(len(ordinary), len(release)))
kinds = [("Release days", len(release), *count.values()), ("Ordinary days", len(ordinary), *per.values())]
print("Kind of day | Days | No fall | Fell, came back | Fell, did not come back")
for k in kinds:
    print(" | ".join(map(str, k)))
print("\nThe ordinary days with a lasting fall, in", len(groups), "groups:", "; ".join(", ".join(map(day, g)) for g in groups))
print("Ordinary days with no release inside the days compared:", len(clear), f"({day(clear[0])} to {day(clear[-1])}); with a lasting fall:", len(clear_hits))
print(f"Chance of at least one lasting fall in {len(release)} different ordinary days:", rounded(Decimal(chance.numerator) / Decimal(chance.denominator), "0.0001"))
listed = {r["session"]: (r["kind"], r["result"], r["release_inside"]) for r in read("ordinary_days.csv")}
check("ordinary_days.csv", listed, {d: ("release day" if d in release else "ordinary day", every[d], "yes" if inside(d) else "no") for d in every})

print("\n3. Around 22 October and 8 December\n")
market = {r["session"]: r for r in read("market_levels.csv")}
o0, o1, o2, oz = "2026-10-20", "2026-10-21", "2026-10-23", "2026-11-06"
d0, d1, d2, dz = "2026-12-04", "2026-12-07", "2026-12-09", "2026-12-23"
moves = [("SpaceX", o0, o1), ("SpaceX", o1, o2), ("SpaceX", o1, oz), ("SP500", o1, o2), ("SP500", o1, oz),
         ("SpaceX", d1, d2), ("SpaceX", d1, dz), ("SP500", d1, d2), ("SP500", d1, dz), ("NASDAQCOM", d1, d2), ("NASDAQCOM", d1, dz)]
said, per_cent = set(), set()
for name, a, b in moves:
    x, y = (text[a], text[b]) if name == "SpaceX" else (f"{Decimal(market[a][name]):,.2f}", f"{Decimal(market[b][name]):,.2f}")
    c = rounded(change(x.replace(",", ""), y.replace(",", "")))
    print(f"{name}: {x} on {day(a)}, {y} on {day(b)}, {c:+}%")
    said |= {x, y}
    per_cent.add(str(abs(c)))
said.add(text[d0])
s1, s2 = "2026-11-11", "2026-11-20"
lost = [-rounded(change(a, b)) for a, b in ((market[s1]["SP500"], market[s2]["SP500"]), (text[s1], text[s2]))]
print(f"In November, from the close of {day(s1)} to that of {day(s2)}: the S&P 500 lost {lost[0]}%, SpaceX {lost[1]}%")
beside = {d: rule(d)[0] for d in ("2026-10-21", "2026-10-22", "2026-10-23")}
print("If the release had come a day earlier or later:", "; ".join(f"{day(d)}: {o}" for d, o in beside.items()))
check("the days beside 22 October", list(beside.values()), [BACK, LASTING, NONE])
daily = [abs(change(close[a], close[b])) for a, b in zip(days, days[1:])]
average = rounded(sum(daily) / len(daily))
print(f"Average daily move of SpaceX, up or down: {average}%")

against = read("index_grades.csv")
check("the days in index_grades.csv", {r["session"]: r["kind"] for r in against}, {d: k for d, (k, _, _) in listed.items()})
worse = {k: [r["session"] for r in against if r["kind"] == k and r["result"] == LASTING] for k in ("release day", "ordinary day")}
print("Against the S&P 500, a lasting fall on", "; ".join(f"{len(x)} {k}s ({', '.join(map(day, x))})" for k, x in worse.items()))

print("\n4. Dates to come\n")
to_come = []
for r in steps:
    if r["state"] == "to come":
        one = (r["release_day_words"], shares(r["up_to_shares"]))
        if r["release_day"] and to_come and to_come[-1][0] == r["release_day"]:  # two steps on one day stand in one row
            to_come[-1] = (r["release_day"], to_come[-1][1], *to_come[-1][2:], one[1])
        else:
            to_come.append((r["release_day"], *one))
to_come = [x[1:] for x in to_come]
for x in to_come:
    print(" | ".join(x))

print("\n5. Anthropic\n")
prices = read("anthropic_prices.csv")
private, offer = (Decimal(next(r["dollars"] for r in prices if r["kind"] == k)) for k in ("last private round", "offer"))
closes = [(r["date"], r["dollars"]) for r in prices if r["kind"] == "close"]
low = min(closes, key=lambda x: (Decimal(x[1]), x[0]))
for what, dollars in (("offer", str(offer)), ("first close", closes[0][1]), ("last close, " + day(closes[-1][0]), closes[-1][1]), ("lowest close, " + day(low[0]), low[1])):
    print(f"{what}: {dollars} dollars, {rounded(Decimal(dollars) / private, '0.01')} times the last private round")
said |= {str(offer), closes[0][1], closes[-1][1], low[1], str(rounded(offer / private, "0.01")), str(rounded(Decimal(closes[-1][1]) / private, "0.01"))}

print("\n6. The offer, and the reports of insiders\n")
offer = {r["item"]: Decimal(r["shares"]) for r in read("offer.csv")}
part = rounded(offer["offered on 12 June 2026"] / offer["all shares after the offer"] * 100, "1")
print(f"Offered when trading began: {part}% of all shares")
trades = read("insider_reports.csv")


def in_the_days_after(d, kind, who=None):
    i = days.index(d)
    return sum(int(r["shares"]) for r in trades if r["kind"] == kind and days[i + 1] <= r["trade_date"] <= days[i + 11] and who in (None, r["who"]))


sold = {d: in_the_days_after(d, "sale") for d in ("2026-10-22", "2026-12-08")}
given = in_the_days_after("2026-12-08", "gift", "Elon Musk")
print("Reported sales in the days compared:", "; ".join(f"after {day(d)}: {n:,}" for d, n in sold.items()), "| given away by Elon Musk after 8 December:", f"{given:,}")
check("reported sales after 22 October", sold["2026-10-22"], 0)
said.add(f"{sold['2026-12-08']:,}")
per_cent |= {str(part), str(average)}
WORDS = "no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
in_words = lambda n: WORDS[n] if n < len(WORDS) else str(n)
phrases = {f"The price fell {rounded(abs(fall), '1')}%, from {top_day[1]} dollars on {day(top_day[0])} to {low_day[1]} dollars on {day(low_day[0])}",
           f"highest close of {top_day[1]} dollars on {day(top_day[0])}", f"On {day(low_day[0])}, the last day before the first release, it closed at {low_day[1]} dollars",
           f"The last {len(under)} closes before that release, from {day(under[0]['date'])} on, were below the offer price of {offer_price:.0f} dollars",
           f"is about {rounded(Decimal(chance.numerator) * 100 / Decimal(chance.denominator), '1')}%"}
phrases |= {f"{x}%" for x in per_cent} | {f"{rounded(Decimal(given) / 10**6, '1')} million shares", f"{len(hits)} of {len(ordinary)}", f"S&P 500 dropped {lost[0]}%", f"while SpaceX fell {lost[1]}%",
           f"{in_words(len(worse['ordinary day'])).capitalize()} of the {len(ordinary)} ordinary days also show one",
           f"{in_words(len(worse['release day']))} of the {in_words(len(release))} release days, " + " and ".join(str(int(d[-2:])) for d in worse["release day"]) + " October"}

# The comparison with the paper. It goes by numbers and not by sentences, so other words do not disturb it.
paper = PAPER.read_text(encoding="utf-8")
numbers = lambda s: re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?", s)
in_tables = [numbers(line) for line in paper.splitlines() if line.startswith("|")]
for line in (*(" | ".join(t) for t in table), *(" | ".join(map(str, k)) for k in kinds), *(" | ".join(x) for x in to_come)):
    if numbers(line) not in in_tables:
        problems.append("no row of the paper's tables holds the numbers of: " + line)
body = set(numbers(re.sub(r"(?m)^\|.*$", "", paper.split("\n## Sources")[0])))
said |= {str(len(clear)), str(len(hits)), str(len(ordinary)), str(rounded(Decimal(chance.numerator) * 100 / Decimal(chance.denominator), "1"))}
for x in sorted(said):
    if x not in body:
        problems.append("the text of the paper does not hold the figure " + x)
for x in sorted(phrases):
    if not re.search(r"(?<![\d.,])" + re.escape(x), paper):
        problems.append("the text of the paper does not hold the words " + x)

print()
if problems:
    print("DIFFERENT:\n" + "\n".join("- " + p for p in problems))
    sys.exit(1)
print(f"all agree: {len(table)} release days, {len(every)} days in all, {len(said) + len(phrases)} figures in the text")
