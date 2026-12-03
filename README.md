# Private Equity Portfolio Monitoring

Quarterly portfolio reporting for a private equity fund programme, seen from the investor (LP) side. The
project does three things:

- reconciles the same portfolio across three systems: fund manager reports, an internal portfolio system and
  the accounting ledger;
- explains every difference in an exception log, with a reason, a suggested owner and an action;
- computes NAV, DPI, RVPI, TVPI, MOIC, IRR and a quarter-on-quarter NAV bridge, and writes a short quarterly
  update for senior management.

One command rebuilds everything from a seeded simulation.

> **Personal project on simulated data.** It is not affiliated with GIC or any fund manager, and it contains no
> real GIC, fund or company data. Harbourline Capital and every fund, manager and company name are fictional;
> any resemblance to a real firm is coincidental.

**Report:** [`reports/quarterly_portfolio_update.md`](reports/quarterly_portfolio_update.md) ·
**Exception log:** [`reports/exception_log.csv`](reports/exception_log.csv)

[![CI](https://github.com/GUOXIAOJUN0908/pe-portfolio-monitoring/actions/workflows/ci.yml/badge.svg)](https://github.com/GUOXIAOJUN0908/pe-portfolio-monitoring/actions/workflows/ci.yml)

## The question

Harbourline Capital (fictional) has committed USD 2.1bn to 10 private equity funds. Each quarter it receives
three versions of the same portfolio:

- manager statements and schedules of investments, each in the fund's own currency;
- an internal portfolio system, in USD, loaded by hand from those statements;
- an accounting ledger of capital calls and distributions.

Before anything goes to senior management, the numbers must agree, and every difference must have an
explanation and an owner. Then the question is what happened to the portfolio this quarter, and what needs
attention.

## Headline results (Q3 2026)

| Area | Finding |
|---|---|
| Portfolio | NAV USD 1.72bn, down 2.9% in the quarter: valuations +USD 48.5m, distributions -USD 91.5m, FX -USD 12.9m |
| Performance | Net TVPI 1.60x, DPI 0.69x, net IRR 11.5% since first close; gross MOIC 1.95x |
| Reconciliation | 23 breaks over eight quarters from 8 root causes, all explained and assigned an owner; largest: a EUR NAV keyed in as USD, understating NAV by USD 47.7m |
| Valuation | One company held at a flat value for four quarters while EBITDA fell 21%; about USD 6.1m too high at the LP's share if marked at its earlier multiple |
| Data quality | 16 checks on the raw sources; the 6 that fail each trace to a root cause above |
| Coverage | 9 of 10 manager reports in; the missing fund (8% of NAV) is shown as a roll-forward estimate |

![Reconciliation findings by root cause](reports/figures/reconciliation_breaks.png)

## Approach

1. **Simulate the sources** ([`pe_data.py`](pe_data.py)). The data covers:
   - 10 funds from 10 managers, in USD, EUR, GBP and JPY, with vintages from 2016 to 2023;
   - 60 portfolio companies in five sectors, with quarterly EBITDA, net debt and fair values;
   - 8 quarters of manager reports and internal records, and a ledger going back to each fund's first close.

   Nine problems are **planted** so that the reconciliation can be checked against a known truth (see below).
   The data also contains look-alikes that a careless rule would flag:
   - new investments held at cost while their EBITDA moves;
   - identical management fee calls in successive quarters;
   - FX rate source differences within tolerance;
   - large valuation swings that both sources agree on.
2. **Check data quality** ([`pemon/sql/data_quality.sql`](pemon/sql/data_quality.sql)). Sixteen rules run on
   the raw sources, such as:
   - statements roll forward;
   - every company maps to an internal ID;
   - NAV currency matches the fund;
   - no ledger entry repeats.
3. **Reconcile in DuckDB SQL** ([`pemon/sql/`](pemon/sql)). The SQL matches:
   - fund NAVs;
   - company valuations, through the manager-ID cross-reference;
   - quarterly cash flows.

   It also collects the evidence that each explanation needs: unmatched pairs with the same cost and value,
   normalised-name duplicates, repeated ledger entries, entries near a quarter end, and valuations unchanged
   while EBITDA moved. It uses CTEs, full outer joins, window functions and a gaps-and-islands query.
4. **Explain every break** ([`pemon/recon.py`](pemon/recon.py)). Each rule tests one explanation against the
   numbers and applies only if it accounts for the whole difference. For example, the internal USD value equals
   the manager's EUR value, so no FX conversion was applied. Each break gets:
   - an explanation in plain English;
   - a suggested owner and an action;
   - its impact on the LP's reported figures.

   Anything no rule explains is logged as "Unexplained", and the tests require there to be none.
5. **Compute the metrics** ([`pemon/metrics.py`](pemon/metrics.py)) on the reconciled book of record. NAV comes
   from manager statements and cash from the ledger after the duplicate is removed. The metrics are:
   - DPI, RVPI and TVPI, in USD and in each fund's currency;
   - net IRR (XIRR);
   - gross MOIC;
   - a NAV bridge (contributions, distributions, valuation change, FX translation);
   - sector look-through exposure and a watchlist.
6. **Write the update** ([`pemon/report.py`](pemon/report.py)): a one-page summary, next steps by owner, five
   charts and the reconciliation detail. Every number and sentence is filled in by code with simple rules, with
   no language model involved.
7. **Test** ([`tests/`](tests)). 23 tests check that:
   - each planted problem is found, and nothing else;
   - every break is explained and owned;
   - applying the suggested fixes to the sources clears the breaks;
   - XIRR matches Excel's documented example;
   - the NAV bridge closes and chains from quarter to quarter;
   - the report has no unfilled values.

## Planted problems and what the reconciliation found

| Planted in the data | How it shows up | Suggested owner |
|---|---|---|
| A EUR NAV keyed into the internal system as USD (F07, Q2 2026) | Internal USD value equals the manager's EUR value; the quarter's 5 holdings carry the same error | Portfolio data team |
| Internal NAV still based on the previous quarter's statement (F02, Q1 2026) | As-of date is a quarter early; the gap equals the quarter's valuation change | Portfolio data team |
| A call due 31 Dec 2025 that settled on 2 Jan 2026 (F06) | Ledger short in Q4, long by the same amount in Q1; nets to zero | Fund accounting |
| Company renamed by its manager; cross-reference not updated (F03) | Unmatched pair with identical cost and value, five quarters | Reference data team |
| Company created twice in the internal master (F08) | Internal-only record with the same normalised name and value | Reference data team |
| Last quarter's company values carried forward (F09, Q4 2025) | Internal value equals its own prior quarter; the manager's moved | Portfolio data team |
| Fair value held flat for four quarters while EBITDA fell (F06) | Not a break (both sources agree): flagged as a valuation question | Investment team |
| Manager's Q3 2026 report not received (F04) | Internal NAV is a roll-forward estimate | Portfolio reporting |
| A distribution booked twice (F01, Q2 2025) | Ledger exceeds the manager by exactly one entry; two journals share every field | Fund accounting |

## Run it

Requires Python 3.9 or later.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pemon    # writes data/sources/, the report, exception log, data quality results and figures (about 3 seconds)
pytest -q          # 23 tests
```

## Project structure

```
pe_data.py                       simulated sources with planted problems and look-alikes; data/truth.json
data/sources/                    the three source extracts and FX rates as CSV (generated)
pemon/
  sql/01_staging.sql ... 08_reporting.sql   staging, NAV / holdings / cash reconciliation, evidence, book of record
  sql/data_quality.sql           16 data quality rules
  db.py                          loads the CSVs into DuckDB and runs the SQL
  quality.py                     runs the data quality rules
  recon.py                       explains every break; exception log and root causes
  metrics.py                     DPI, RVPI, TVPI, XIRR, gross MOIC, NAV bridge, sectors, watchlist
  charts.py                      report figures (matplotlib)
  report.py                      whole pipeline: python -m pemon
reports/
  quarterly_portfolio_update.md  generated update (do not edit; edit report_template.md)
  report_template.md             narrative with placeholders for every number
  exception_log.csv              every break: explanation, owner, action, status
  data_quality.csv               result of each data quality rule
  results.json                   metrics, reconciliation and data quality results, machine-readable
  figures/
tests/                           planted-truth checks, fix-and-rerun, metrics, report completeness
```

## Simplifications

- One fund per manager, and the LP's share of each fund is fixed. Fees are called as they are charged, carried
  interest is 20% deal by deal with no hurdle, and fund cash is ignored apart from a small working-capital balance.
- Where a manager report is missing, NAV is rolled forward with the quarter's cash flows and no valuation
  change. Many LPs do this, and the update labels it as an estimate.
- FX rates are simulated, and so is the small difference between the internal system's rates and the reference
  rates.
- Owners and team names are generic functions of an LP's operations, not any real organisation's structure.
