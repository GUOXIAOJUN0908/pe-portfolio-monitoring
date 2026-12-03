# Private Equity Fund Portfolio: {quarter} Update

*Harbourline Capital (fictional) · LP share of {n_funds} funds, USD · as at {period_end}, manager reports received
by {cutoff}. Every fund, manager, company and figure in this update is simulated; the data has known problems
planted in it so that the reconciliation can be checked.*

## Summary

- **NAV.** {nav_sentence}
- **Performance.** Net TVPI **{tvpi}** ({prev_quarter}: {tvpi_prev}), DPI **{dpi}** ({dpi_prev}), net IRR
  **{irr}** since first close ({irr_prev}).
- **Cash.** {cash_sentence} Unfunded commitments: {unfunded}.
- **Funds.** {movers_sentence}
- **Sectors.** {sector_sentence}
- **Watchlist.** {watch_sentence}
- **Data.** {data_sentence}

**Next steps, by owner**

{next_steps}

## 1. Portfolio at a glance

{kpi_table}

![Eight quarters of NAV, cash flows and multiples](figures/nav_history.png)

## 2. What moved NAV in {quarter}

![NAV bridge](figures/nav_bridge.png)

{fx_sentence}

USD m:

{bridge_table}

Opening and closing NAV are converted at quarter-end rates; calls, distributions and the valuation change at the
quarter's average rate, so FX is the translation effect alone. Valuation change is net of fees and carried
interest. "(est.)": the manager's report has not arrived, so the NAV is the previous statement rolled forward
with the quarter's cash flows and no valuation change.

## 3. Fund performance

USD m, since first close:

{fund_table}

![Fund performance](figures/fund_performance.png)

- The three largest funds ({top3}) hold {top3_share} of NAV.
- Gross MOIC across the portfolio is {gross_moic} against a net TVPI of {net_tvpi}: the gap is management fees and
  carried interest.
- Currency matters for non-USD funds: {fx_fund} returns {fx_fund_tvpi} in USD but {fx_fund_tvpi_local} in
  {fx_fund_ccy}.

## 4. Sectors and watchlist

![Sector exposure](figures/sector_exposure.png)

A company is on the watchlist if its value fell {value_drop} or more in the quarter, its EBITDA fell
{ebitda_drop} or more year on year, its net debt is {leverage_limit} EBITDA or more, or its value has not moved
for three quarters while EBITDA has.

{watch_table}

## 5. Data quality and reconciliation

The three sources were matched for all eight quarters: {n_nav} fund NAVs (manager statement vs internal system),
{n_holdings} company valuations (schedule of investments vs internal holdings, through the company-ID
cross-reference) and {n_cash} quarterly cash totals (capital account vs accounting ledger). Every difference above
tolerance is in [`exception_log.csv`](exception_log.csv) with an explanation, a suggested owner and an action.

{issue_table}

LP impact is the largest effect in any one quarter on the LP's reported figures if the break were not corrected.
Detail for each root cause, the tolerance test and the data quality checks are in Appendix B.

![Breaks by root cause](figures/reconciliation_breaks.png)

## Appendix A: definitions and method

| Term | Definition |
|---|---|
| NAV | The LP's share of fund net asset value, from the manager's capital account statement |
| Paid-in | Capital called, including management fees, from the accounting ledger |
| DPI | Distributed / paid-in: cash returned |
| RVPI | NAV / paid-in: value still in the funds |
| TVPI | DPI + RVPI: total value per dollar paid in, net of fees and carried interest |
| Net IRR | XIRR of the LP's dated calls and distributions, with NAV as a final inflow at the period end |
| Gross MOIC | (Realised proceeds + fair value) / cost over a fund's investments, before fees and carried interest |
| Look-through value | Company fair value x the LP's share of the fund, before carried interest |

**Book of record.** NAV comes from manager statements; cash from the accounting ledger after the duplicate entry
is removed; FX from the reference rates (quarter-end close and quarter average). The internal system is checked,
not used.

**Sources.** Manager reports: {rows_gp_cap} capital account statements and {rows_gp_soi} schedule-of-investment
rows. Internal system: {rows_int_nav} fund NAVs and {rows_int_hold} company holdings. Accounting ledger:
{rows_ledger} cash flows since each fund's first close. Rebuild everything with `python -m pemon`.

## Appendix B: reconciliation detail

What each root cause looks like, in the exception log's words:

{key_breaks}

**Differences within tolerance.** {n_nonzero} of the {n_matched} matched items still differ, by at most
{max_tol_diff} ({max_tol_rel} of value). The internal system converts at its own FX rates: recomputing with those
rates leaves at most {max_residual}, so the whole difference is the FX rate source.

**Data quality checks.** {n_checks} rules run on the raw sources before matching ([`pemon/sql/data_quality.sql`](../pemon/sql/data_quality.sql));
{n_failed} fail, and each failure is explained by a root cause above. Results are in [`data_quality.csv`](data_quality.csv).

{dq_table}
