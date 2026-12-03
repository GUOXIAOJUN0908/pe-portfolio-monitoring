-- Cash flows: contributions and distributions in the manager's capital account vs the accounting ledger,
-- by quarter (manager: due date; ledger: value date), in the fund's currency. Cash should agree to the cent;
-- the tolerance of USD 1,000 only absorbs rounding.
CREATE OR REPLACE TABLE rec_cash AS
WITH gp AS (
    SELECT fund_id, period_end, currency, avg_rate, 'Capital call' AS flow_type, contributions AS gp_amount
    FROM stg_gp_nav
    UNION ALL
    SELECT fund_id, period_end, currency, avg_rate, 'Distribution', distributions
    FROM stg_gp_nav
),
acct AS (
    SELECT fund_id, period_end, flow_type, sum(amount_local) AS acct_amount, count(*) AS acct_entries
    FROM stg_ledger
    GROUP BY ALL
)
SELECT gp.fund_id, gp.period_end, gp.flow_type, gp.currency, gp.avg_rate,
       gp.gp_amount, coalesce(acct.acct_amount, 0) AS acct_amount, coalesce(acct.acct_entries, 0) AS acct_entries,
       coalesce(acct.acct_amount, 0) - gp.gp_amount AS diff_local,
       (coalesce(acct.acct_amount, 0) - gp.gp_amount) * gp.avg_rate AS diff_usd,
       CASE WHEN abs(coalesce(acct.acct_amount, 0) - gp.gp_amount) * gp.avg_rate <= 1000 THEN 'Matched'
            ELSE 'Break' END AS recon_status
FROM gp
LEFT JOIN acct USING (fund_id, period_end, flow_type)
ORDER BY 1, 2, 3;
