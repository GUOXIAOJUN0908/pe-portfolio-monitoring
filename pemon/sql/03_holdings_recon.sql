-- Company valuations: manager schedule of investments vs internal holdings, matched on internal company ID
-- through the manager-ID cross-reference. Fund-level fair values (100%), compared in USD.
CREATE OR REPLACE TABLE rec_holdings AS
WITH gp AS (
    SELECT *, lag(fair_value) OVER (PARTITION BY fund_id, gp_company_id ORDER BY period_end) AS gp_prev_fair_value
    FROM stg_gp_holdings
),
it AS (
    SELECT *,
           lag(fair_value_local) OVER (PARTITION BY fund_id, company_id ORDER BY period_end) AS int_prev_fair_value,
           lag(period_end) OVER (PARTITION BY fund_id, company_id ORDER BY period_end) AS int_prev_period
    FROM stg_int_holdings
)
SELECT coalesce(gp.fund_id, it.fund_id) AS fund_id,
       coalesce(gp.period_end, it.period_end) AS period_end,
       gp.gp_company_id, gp.company_id AS gp_mapped_company_id, it.company_id AS int_company_id,
       gp.company_name AS gp_company_name, it.company_name AS int_company_name, it.created_date AS int_created_date,
       gp.cost AS gp_cost, it.cost_local AS int_cost,
       gp.fair_value AS gp_fair_value, gp.gp_prev_fair_value, gp.fair_value_usd AS gp_fair_value_usd,
       it.fair_value_local AS int_fair_value, it.int_prev_fair_value, it.int_prev_period,
       it.fx_rate AS int_fx_rate, it.fair_value_usd AS int_fair_value_usd,
       it.fair_value_usd - gp.fair_value_usd AS diff_usd,
       greatest(10000, 0.0005 * abs(coalesce(gp.fair_value_usd, it.fair_value_usd))) AS tolerance_usd,
       CASE WHEN gp.gp_company_id IS NULL THEN 'Internal only'
            WHEN it.company_id IS NULL THEN 'Manager only'
            WHEN abs(it.fair_value_usd - gp.fair_value_usd)
                 <= greatest(10000, 0.0005 * abs(gp.fair_value_usd)) THEN 'Matched'
            ELSE 'Break' END AS recon_status
FROM gp
FULL OUTER JOIN it
  ON gp.fund_id = it.fund_id AND gp.period_end = it.period_end AND gp.company_id = it.company_id
ORDER BY 1, 2, 3, 5;
