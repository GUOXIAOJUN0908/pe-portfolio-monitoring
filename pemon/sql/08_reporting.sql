-- Book of record for reporting, after reconciliation:
-- * NAV comes from the manager statements. Where a statement has not arrived, the previous statement is rolled
--   forward with the quarter's ledger cash flows, with no valuation change assumed.
-- * Cash comes from the accounting ledger with repeated entries removed.

CREATE OR REPLACE VIEW ledger_clean AS
SELECT *
FROM stg_ledger
QUALIFY row_number() OVER (PARTITION BY fund_id, flow_type, description, value_date, amount_local
                           ORDER BY booked_date, journal_id) = 1;

CREATE OR REPLACE TABLE nav_book AS
WITH ledger_q AS (
    SELECT fund_id, period_end,
           coalesce(sum(amount_local) FILTER (WHERE flow_type = 'Capital call'), 0) AS calls,
           coalesce(sum(amount_local) FILTER (WHERE flow_type = 'Distribution'), 0) AS distributions
    FROM ledger_clean
    GROUP BY ALL
),
b AS (
    SELECT r.fund_id, r.period_end, r.fund_currency AS currency,
           r.gp_nav_local IS NULL AS estimated,
           coalesce(r.gp_nav_begin, r.gp_prev_nav_local) AS nav_begin,
           coalesce(r.gp_contributions, l.calls, 0) AS contributions,
           coalesce(r.gp_distributions, l.distributions, 0) AS distributions,
           r.gp_nav_local
    FROM rec_nav r
    LEFT JOIN ledger_q l USING (fund_id, period_end)
)
SELECT fund_id, period_end, currency,
       CASE WHEN estimated THEN 'Roll-forward estimate' ELSE 'Manager statement' END AS nav_basis,
       nav_begin, contributions, distributions,
       coalesce(gp_nav_local, nav_begin + contributions - distributions) AS nav_end
FROM b
ORDER BY fund_id, period_end;

-- Quarterly NAV bridge in USD. Opening and closing NAV at closing rates; contributions, distributions and the
-- valuation change (net of fees and carried interest) at the quarter's average rate; FX is the translation
-- difference that remains.
CREATE OR REPLACE TABLE nav_bridge AS
WITH b AS (
    SELECT n.fund_id, n.period_end, n.currency, n.nav_basis,
           n.nav_begin * p.close_rate AS nav_begin_usd,
           n.contributions * fx.avg_rate AS contributions_usd,
           -n.distributions * fx.avg_rate AS distributions_usd,
           (n.nav_end - n.nav_begin - n.contributions + n.distributions) * fx.avg_rate AS valuation_usd,
           n.nav_end * fx.close_rate AS nav_end_usd
    FROM nav_book n
    JOIN fx_quarter fx ON fx.currency = n.currency AND fx.period_end = n.period_end
    JOIN fx_quarter p ON p.currency = n.currency AND p.period_end = last_day(n.period_end - INTERVAL 3 MONTH)
)
SELECT *, nav_end_usd - nav_begin_usd - contributions_usd - distributions_usd - valuation_usd AS fx_usd
FROM b
ORDER BY fund_id, period_end;

-- Cumulative paid-in capital and distributions since first close, at each quarter end in the window.
CREATE OR REPLACE TABLE fund_cash AS
SELECT f.fund_id, q.period_end,
       coalesce(sum(l.amount_local) FILTER (WHERE l.flow_type = 'Capital call'), 0) AS paid_in_local,
       coalesce(sum(l.amount_usd) FILTER (WHERE l.flow_type = 'Capital call'), 0) AS paid_in_usd,
       coalesce(sum(l.amount_local) FILTER (WHERE l.flow_type = 'Distribution'), 0) AS distributed_local,
       coalesce(sum(l.amount_usd) FILTER (WHERE l.flow_type = 'Distribution'), 0) AS distributed_usd
FROM int_funds f
CROSS JOIN (SELECT DISTINCT period_end FROM rec_nav) q
LEFT JOIN ledger_clean l ON l.fund_id = f.fund_id AND l.value_date <= q.period_end
GROUP BY ALL
ORDER BY 1, 2;
