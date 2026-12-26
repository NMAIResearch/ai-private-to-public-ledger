#!/usr/bin/env python3
"""Two tests of the grading program, ledger_grading.py. They need Python 3 only, and no network.

    python3 test_grading.py

1. Real closes: the program's own rule is run on the closes in spcx_closes.csv. It has to give the nine results in
   nine_grades.csv again.
2. Invented closes: the whole program reads saved pages that this test invents, and grades 8 December 2026. The expected
   results stand below. They include the one change of 24 December 2026: a close finer than a cent is shown on the release
   day and stops the grade on every compared day.

AI disclosure: the research was directed by the author; this program was written with AI assistance
(Claude Opus 5.6, Anthropic).
NMAI Research, CC BY 4.0.
"""
import csv
import concurrent.futures
import datetime as dt
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "ledger_grading.py"
RULE = HERE / "spcx_lockup_capture_protocol_v7.md.txt"
NONE, BACK, LASTING = "no fall", "fall, recovered", "fall, not recovered"
spec = importlib.util.spec_from_file_location("ledger_grading", TOOL)
sys.dont_write_bytecode = True
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
bad = total = 0


def expect(name, found, wanted):
    global bad, total
    total += 1
    bad += found != wanted
    print("ok  " if found == wanted else "BAD ", name, "" if found == wanted else f"| found {found}, wanted {wanted}")


def read(name):
    with (HERE / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


print("1. Real closes\n")
closes = read("spcx_closes.csv")
days = [r["session"] for r in closes]
for record in read("nine_grades.csv"):
    i = days.index(record["release_day"])
    window = [{"exchange": r["exchange_close"] or None, "second": r["second_source_close"] or None, "third": None, "factor": None,
               "halted": False} for r in closes[i - 1:i + 12]]
    window[1]["exchange"] = window[1]["second"] = None  # the release day itself is never compared
    g = tool.grade_closes(window)
    expect(record["release_day"], (g["outcome"], g["evidence_status"]), (record["outcome"], record["evidence"]))

print("\n2. Invented closes, 8 December 2026\n")
WINDOW = [d for d in days if "2026-12-07" <= d <= "2026-12-23"]
RELEASE, ASKED = "2026-12-08", "2026-12-23T23:00:00Z"


def exchange_page(values):
    rows = [{"date": dt.date.fromisoformat(d).strftime("%m/%d/%Y"), "close": "$" + p, "volume": "1,000", "open": "$1.00", "high": "$1.00",
             "low": "$1.00"} for d, p in sorted(values.items(), reverse=True)]
    return json.dumps({"data": {"symbol": "SPCX", "totalRecords": len(rows), "tradesTable": {"asOf": None, "headers": {"date": "Date",
                       "close": "Close/Last"}, "rows": rows}}, "message": None, "status": {"rCode": 200, "bCodeMessage": None, "developerMessage": None}})


def second_page(values):
    out = "<html><title>INVENTED</title><table><thead><tr>" + "".join(
        f"<th>{n}</th>" for n in ("Date", "Open", "High", "Low", "Close", "Adj. Close", "Change", "Volume")) + "</tr></thead><tbody>"
    for d, p in sorted(values.items(), reverse=True)[:50]:
        x = dt.date.fromisoformat(d)
        out += "<tr>" + "".join(f"<td>{c}</td>" for c in (f"{x:%b} {x.day}, {x.year}", "1.00", "1.00", "1.00", p, p, "0.00%", "10")) + "</tr>"
    return out + "</tbody></table></html>"


def run(before, after, later, exchange_changes, second_changes):
    """Returns the result and the evidence for 8 December, or the program's refusal."""
    values = {d: "70.00" for d in days if d < WINDOW[0]} | dict(zip(WINDOW, [before, "250.12", after] + [later] * 10))
    first = {d: p for d, p in (values | exchange_changes).items() if p}
    other = {d: p for d, p in (values | second_changes).items() if p}
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        capture = folder / "capture_invented"
        (capture / "originals").mkdir(parents=True)
        log = []
        for source, page in (("exchange", exchange_page(first)), ("second", second_page(other))):
            data = page.encode()
            (capture / f"originals/{source}.body").write_bytes(data)
            (capture / f"originals/{source}.headers").write_text("invented: true\n")
            log.append({"source": source, "url": f"https://{source}.invalid/", "url_effective": f"https://{source}.invalid/",
                        "requested_at_utc": ASKED, "http_status": 200, "size_download": len(data), "headers_file": f"originals/{source}.headers",
                        "body_file": f"originals/{source}.body", "sha256": hashlib.sha256(data).hexdigest(), "user_agent": "invented",
                        "via": "curl", "note": "invented"})
        (capture / "CAPTURE_LOG.jsonl").write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in log))
        base = [sys.executable, "-I", "-B", str(TOOL)]
        table, grade = folder / "table.json", folder / "grade"
        for words in (["extract", "--capture", capture, "--calendar", HERE / "session_calendar.json", "--out", table],
                      ["grade", "--table", table, "--capture", capture, "--calendar", HERE / "session_calendar.json", "--roster", HERE / "roster.json",
                       "--registration", HERE / "registration.json", "--protocol", RULE, "--out", grade]):
            r = subprocess.run(base + [str(w) for w in words], capture_output=True, text=True)
            if r.returncode:
                return r.stderr.strip()
        g = json.loads((grade / "GRADE_clause-e-180.json").read_text(encoding="utf-8"))
        return g["outcome"], g["evidence_status"]


FALLS, FINER = ("100.00", "99.99", "99.99"), {RELEASE: "250.123"}
CASES = [
    ("falls and stays below", (*FALLS, {}, {}), (LASTING, "corroborated")),
    ("comes back on the tenth day, to the cent", ("100.00", "90.00", "99.99", {WINDOW[-1]: "100.00"}, {WINDOW[-1]: "100.00"}), (BACK, "corroborated")),
    ("the same close is no fall", ("100.00", "100.00", "80.00", {}, {}), (NONE, "corroborated")),
    ("a day only one source has", (*FALLS, {}, {WINDOW[5]: None}), (LASTING, "single-source")),
    ("a day neither source has", (*FALLS, {WINDOW[5]: None}, {WINDOW[5]: None}), (None, "unresolved")),
    ("two sources that disagree on the deciding close", ("100.00", "99.99", "90.00", {}, {WINDOW[2]: "100.01"}), (None, "unresolved")),
    ("finer than a cent on the release day, falls", (*FALLS, FINER, {}), (LASTING, "corroborated")),
    ("finer than a cent on the release day, no fall", ("100.00", "100.00", "80.00", FINER, {}), (NONE, "corroborated")),
    *((f"finer than a cent on {d}, a compared day, is refused", (*FALLS, {d: "99.995"}, {}), "finer than a cent on a compared day") for d in WINDOW if d != RELEASE),
]
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    results = list(pool.map(lambda case: run(*case[1]), CASES))
for (name, _, wanted), found in zip(CASES, results):
    if isinstance(wanted, str):
        expect(name, isinstance(found, str) and wanted in found, True)
    else:
        expect(name, found, wanted)

print(f"\n{total - bad} of {total} as expected")
sys.exit(1 if bad else 0)
