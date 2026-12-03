-- Unmatched holdings explained by identifiers.
-- * Renamed company: a manager-only row and an internal-only row in the same fund and quarter with the same
--   cost and fair value are one company under two identifiers.
-- * Duplicate record: an internal-only row whose normalised name and value repeat another internal record in
--   the same fund and quarter.
CREATE OR REPLACE TABLE rec_id_matches AS
WITH m AS (SELECT * FROM rec_holdings WHERE recon_status = 'Manager only'),
     i AS (SELECT * FROM rec_holdings WHERE recon_status = 'Internal only')
SELECT 'Renamed company ID' AS match_type, m.fund_id, m.period_end,
       m.gp_company_id, i.int_company_id AS company_id, CAST(NULL AS VARCHAR) AS twin_company_id,
       m.gp_company_name AS manager_name, i.int_company_name AS internal_name,
       round(jaro_winkler_similarity(norm_name(m.gp_company_name), norm_name(i.int_company_name)), 3) AS name_similarity,
       m.gp_fair_value_usd AS manager_value_usd, i.int_fair_value_usd AS internal_value_usd,
       CAST(NULL AS DATE) AS created_date
FROM m
JOIN i ON m.fund_id = i.fund_id AND m.period_end = i.period_end
      AND abs(m.gp_cost - i.int_cost) <= 1
      AND abs(m.gp_fair_value_usd - i.int_fair_value_usd) <= m.tolerance_usd
UNION ALL
SELECT 'Duplicate company record', i.fund_id, i.period_end,
       t.gp_company_id, i.int_company_id, t.int_company_id,
       t.int_company_name, i.int_company_name,
       round(jaro_winkler_similarity(norm_name(t.int_company_name), norm_name(i.int_company_name)), 3),
       t.int_fair_value_usd, i.int_fair_value_usd, i.int_created_date
FROM i
JOIN rec_holdings t
  ON t.fund_id = i.fund_id AND t.period_end = i.period_end AND t.int_company_id <> i.int_company_id
 AND t.recon_status IN ('Matched', 'Break')
 AND norm_name(t.int_company_name) = norm_name(i.int_company_name)
 AND abs(t.int_fair_value_usd - i.int_fair_value_usd) <= i.tolerance_usd;
