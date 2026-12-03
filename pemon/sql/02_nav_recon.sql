-- Fund NAV: manager statement vs internal portfolio system, for every fund and quarter in the window.
-- Both sides are compared in USD: the manager's NAV at the reference closing rate, the internal NAV as stored.
-- A difference within tolerance (the larger of USD 10,000 and 0.05% of NAV) counts as matched.
CREATE OR REPLACE TABLE rec_nav AS
WITH quarters AS (
    SELECT DISTINCT period_end FROM int_fund_nav
    UNION
    SELECT DISTINCT period_end FROM gp_capital_accounts
),
expected AS (                       -- every fund should report every quarter after its first close
    SELECT f.fund_id, f.fund_name, f.currency AS fund_currency, q.period_end, fx.close_rate
    FROM int_funds f
    CROSS JOIN quarters q
    JOIN fx_quarter fx ON fx.currency = f.currency AND fx.period_end = q.period_end
    WHERE q.period_end >= f.first_close
),
ledger_q AS (
    SELECT fund_id, period_end,
           coalesce(sum(amount_local) FILTER (WHERE flow_type = 'Capital call'), 0) AS acct_calls,
           coalesce(sum(amount_local) FILTER (WHERE flow_type = 'Distribution'), 0) AS acct_distributions
    FROM stg_ledger
    GROUP BY ALL
),
joined AS (
    SELECT e.fund_id, e.fund_name, e.period_end, e.fund_currency,
           g.nav_begin AS gp_nav_begin, g.contributions AS gp_contributions, g.distributions AS gp_distributions,
           g.net_gain_loss AS gp_net_gain_loss, g.management_fees AS gp_management_fees,
           g.nav_end AS gp_nav_local, g.nav_end_usd AS gp_nav_usd, e.close_rate,
           lag(g.nav_end) OVER (PARTITION BY e.fund_id ORDER BY e.period_end) AS gp_prev_nav_local,
           i.currency AS int_currency, i.nav_local AS int_nav_local, i.fx_rate AS int_fx_rate,
           i.nav_usd AS int_nav_usd, i.as_of_date AS int_as_of_date, i.source AS int_source,
           l.acct_calls, l.acct_distributions
    FROM expected e
    LEFT JOIN stg_gp_nav g USING (fund_id, period_end)
    LEFT JOIN int_fund_nav i USING (fund_id, period_end)
    LEFT JOIN ledger_q l USING (fund_id, period_end)
)
SELECT *,
       int_nav_usd - gp_nav_usd AS diff_usd,
       greatest(10000, 0.0005 * abs(coalesce(gp_nav_usd, int_nav_usd))) AS tolerance_usd,
       CASE WHEN gp_nav_local IS NULL THEN 'Manager report missing'
            WHEN int_nav_usd IS NULL THEN 'Internal NAV missing'
            WHEN abs(int_nav_usd - gp_nav_usd) <= greatest(10000, 0.0005 * abs(gp_nav_usd)) THEN 'Matched'
            ELSE 'Break' END AS recon_status
FROM joined
ORDER BY fund_id, period_end;
