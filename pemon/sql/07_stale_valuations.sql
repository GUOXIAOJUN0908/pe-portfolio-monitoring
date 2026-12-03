-- Manager valuations that have not moved for three or more quarters while the company's EBITDA has moved by
-- 10% or more. The first year after investment is excluded: holding new investments at cost is normal practice.
-- Shown for each fund's latest report, with the fair value implied by applying the multiple at the start of the
-- flat period to current EBITDA and net debt.
CREATE OR REPLACE TABLE stale_valuations AS
WITH s AS (
    SELECT *,
           CASE WHEN fair_value = lag(fair_value) OVER w THEN 0 ELSE 1 END AS new_run
    FROM stg_gp_holdings
    WINDOW w AS (PARTITION BY fund_id, gp_company_id ORDER BY period_end)
),
r AS (
    SELECT *, sum(new_run) OVER (PARTITION BY fund_id, gp_company_id ORDER BY period_end) AS run_id
    FROM s
),
runs AS (
    SELECT *,
           first_value(period_end) OVER run AS flat_since,
           first_value(ebitda_ltm) OVER run AS ebitda_at_start,
           first_value(net_debt) OVER run AS net_debt_at_start,
           row_number() OVER run - 1 AS quarters_unchanged
    FROM r
    WINDOW run AS (PARTITION BY fund_id, gp_company_id, run_id ORDER BY period_end)
),
latest AS (
    SELECT fund_id, max(period_end) AS period_end FROM stg_gp_holdings GROUP BY ALL
)
SELECT runs.fund_id, runs.period_end, gp_company_id, company_id, company_name, sector, currency, investment_date,
       fund_ownership, cost, fair_value, fair_value_usd, close_rate, flat_since, quarters_unchanged,
       ebitda_at_start, ebitda_ltm, ebitda_ltm / ebitda_at_start - 1 AS ebitda_change,
       net_debt / ebitda_ltm AS leverage,
       (fair_value / fund_ownership + net_debt_at_start) / ebitda_at_start AS multiple_at_start,
       fund_ownership * greatest(((fair_value / fund_ownership + net_debt_at_start) / ebitda_at_start) * ebitda_ltm
                                 - net_debt, 0) AS implied_fair_value
FROM runs
JOIN latest USING (fund_id, period_end)
WHERE quarters_unchanged >= 3
  AND abs(ebitda_ltm / ebitda_at_start - 1) >= 0.10
  AND flat_since > investment_date + INTERVAL 12 MONTH;
