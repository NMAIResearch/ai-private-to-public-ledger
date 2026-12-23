# The AI Private-to-Public Ledger, reproduction bundle (v2)

**A pre-registered benchmark for venture marks and liquidity realisation: scoring private AI valuations against primary SEC filings, IPO pricing, and post-listing lock-up mechanics.**

What were AI companies said to be worth in private, and what were they worth when they went public? This is a small dataset with a script that compares the two. It is for readers and researchers who want to check the numbers themselves. Two companies are scored in this version:

| Company | Last private value | Value at IPO | Step |
|---|---|---|---|
| CoreWeave | $23 billion | $23 billion | 1.0x |
| SpaceX | $1,250 billion, as reported at its merger with xAI | $1,770 billion | 1.4x |

**This version stops at 14 August 2026.** It grades no SpaceX share release from 6 August on. The rule for grading them is in `spcx_lockup_capture_protocol_v7.md`. Anthropic has since gone public: see the [Anthropic IPO Addendum](https://doi.org/10.5281/zenodo.25272960).

The paper is `ipo_marks_ledger_v2.md`. It was published as *The AI Private-Valuation Marks-vs-Reality Ledger* through v1.1.1 and retitled at v2. The concept DOI is unchanged.

NMAI Research · ORCID 0009-0003-4213-7769 · CC BY 4.0 · concept DOI [10.5281/zenodo.20672581](https://doi.org/10.5281/zenodo.20672581)

*AI disclosure: the research is the author's; this text was drafted with AI assistance and reviewed by the author. The model, and the conflicts it creates, are named in the Conflict of interest and scope section.*

## The first lock-up result

After an IPO, the earlier owners usually have to wait before they may sell their shares. This wait is called a lock-up. SpaceX's prospectus ends it in steps.

One step, clause (b), would have released up to 455.8 million more shares early. SpaceX's shares (SPCX) had to close at or above **$175.50**, 30% above the $135 offer, on at least five of the ten trading days ending on the first earnings release date. **None of the ten closes reached it.** The best was $125.33, about 29% short. The result is the same for all three possible end dates, 4, 5 and 6 August.

Clause (b) became a checkpoint only in v2, after its result was known. It tests a price condition in the prospectus, not a call this ledger made beforehand.

Two things matter more than this grade.

**v1 specified its prediction badly.** It promised a grade "at the lock-up date". The prospectus sets no such date, but a staged release running to mid-2027. v2 says so and restates the prediction as dated checkpoints.

**The ledger's own lock-up model predicted the wrong direction.** On 6 August up to 911.5 million shares became free to sell, against a float of 638,888,888. The stock rose 6.14%. Short interest stood at 32.5% of the float on 31 July, so short covering may explain the rise. This version does not test that. Short interest as a share of float is now part of the method. One release is not enough to set a threshold, so v2 sets none.

## Contents

| File | What it is |
|---|---|
| `ipo_marks_ledger_v2.md` | the paper |
| `ipo_marks_data.csv` | the marks, 31 rows, one per observation, with a `verified` column carrying `yes`, `pending` or `superseded` |
| `ipo_marks_reproduce.py` | regenerates the ledger tables, including the graded checkpoints, from the CSV |
| `spcx_fetch.py` | re-pulls the price series and short interest, and re-grades clause (b) |
| `spcx_daily.csv` | SPCX daily bars, 12 Jun to 14 Aug 2026 |
| `spcx_daily_secondsource.csv` | the same series from an independent provider, for cross-checking |
| `spcx_short_interest.csv` | bi-monthly settlement short interest, with the filing-derived float and its derivation |
| `spcx_lockup_schedule.csv` | the release ladder exactly as filed, including the 2027 extended and founder dates |
| `skhy_daily.csv` | SK Hynix ADS daily bars from listing |

## Reproduce

```
python3 ipo_marks_reproduce.py   # the ledger and the graded checkpoints
python3 spcx_fetch.py            # re-grade clause (b) from the data on disk
python3 spcx_fetch.py --pull     # re-fetch prices and short interest first, then grade
```

Pure Python 3 standard library. No dependencies, no API keys. Edit the CSV, re-run, the ledger moves.

## What not to conclude

- **A lock-up release is permission to sell, not selling.** Every share figure in the schedule is a ceiling on eligibility. Nothing here says a share was sold.
- **SK Hynix is not a private-mark test.** The company was already listed in Korea, so its US listing scores issue pricing only. It is absent from the public-verdict table by design.
- **This ledger issues no verdict on whether anything is overvalued.** A valuation is a claim about the future. The instrument scores marks against later prices and stops there.
- **One figure is single-sourced**, the 12 June day-1 low used to correct v1, and it is labelled as such in the paper.

## Verification note

The lock-up terms, the release ladder, the tranche sizes, the definition of the first earnings release date, the share counts and the public float are traced to SEC filings: SpaceX Form 424B4, accession 0001628280-26-042639, and Form 10-Q, accession 0001628280-26-052535; SK hynix Inc. Form 424B4, accession 0001193125-26-299963.

The public float of 638,888,888 shares is derived, and the derivation is shown in `spcx_short_interest.csv` and in the paper: the base offering plus the over-allotment the 10-Q states was exercised in full, which ties to the disclosed net proceeds.

Daily prices and short-interest settlements come from the listing exchange's public historical endpoint. That is better than press and it is not a filing. Every close used in a graded claim was cross-checked against an independent provider and matched to the cent across all 43 shared sessions.

Other marks rest on weaker sources, among them press reports and market data. The `source` column shows which. A `yes` in the `verified` column does not mean that a filing was checked. The SpaceX retail-allocation split and the compute-supply arrangement disclosed below are press-reported too.

## Conflict of interest and scope

The research design, method, sourcing decisions and analytical judgements are the
author's. Anthropic Opus 5 assisted with data retrieval, calculation, literature
search and drafting, so this text was artificially generated and was reviewed by
the author before publication. The assisting model is not always a neutral party
to the subject matter, and in this version there are two exposures rather than one.
Anthropic is one of the companies tracked here. This version lists it at its last
reported funding round and does not score it. Separately, Anthropic is reported to
take compute capacity from Colossus, an xAI facility, and xAI merged into SpaceX on
30 January 2026, which is the merger mark this ledger uses as the last private
valuation before the IPO. On that reporting the issuer graded here supplies the
assisting model's maker. Both the merger mark and the compute arrangement come from
press reports, and neither is traced to a filing here.

Guarantee: the SpaceX lock-up terms and share counts and the SK hynix offering are
traced to the filings named in the Verification note, and ipo_marks_reproduce.py
prints the marks, the public verdict and the checkpoint rows from
ipo_marks_data.csv. The table of share releases is in spcx_lockup_schedule.csv, and
no script prints it. A reader can check this without trusting either party.

What the author cannot guarantee: a language model's output can be wrong in
ways that survive review. In prose the error is locally plausible and
consistent in tone with what surrounds it; in code it simply runs, and a wrong
constant or a mis-set filter still returns a clean number. Several methods have
been deployed to mitigate this, including explicit instructions, internal
red-teaming and cross-lab blindspot checks, but the author does not claim the
review is exhaustive. Corrections are logged against the DOI when surfaced.

No warranty is offered beyond the terms of the CC BY 4.0 licence. Independent
analysis and open-science documentation only, not investment advice.
