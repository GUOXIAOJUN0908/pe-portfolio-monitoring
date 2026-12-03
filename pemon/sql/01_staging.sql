-- Staging: reference FX by quarter, name normalisation, and the three sources in comparable shape.

-- Quarter-end closing rate and quarter-average rate, USD per unit of currency (USD = 1).
CREATE OR REPLACE TABLE fx_quarter AS
WITH daily AS (
    SELECT currency, rate_date, usd_per_unit FROM fx_rates
    UNION ALL
    SELECT DISTINCT 'USD', rate_date, 1.0 FROM fx_rates
)
SELECT currency,
       last_day(date_trunc('quarter', rate_date) + INTERVAL 2 MONTH) AS period_end,
       arg_max(usd_per_unit, rate_date) AS close_rate,
       avg(usd_per_unit) AS avg_rate
FROM daily
GROUP BY ALL;

-- Company names without case, punctuation or legal-form suffixes, for matching across systems.
CREATE OR REPLACE MACRO norm_name(s) AS
    trim(regexp_replace(
        regexp_replace(
            regexp_replace(lower(s), '[^a-z0-9 ]', ' ', 'g'),
            '\b(inc|ltd|limited|llc|plc|corp|gmbh|sas|b v|bv|s l|s p a|spa|pte|pvt|k k|kk|jsc|sdn|bhd)\b', ' ', 'g'),
        '\s+', ' ', 'g'));

-- Manager statements with the reference closing and average rates.
CREATE OR REPLACE VIEW stg_gp_nav AS
SELECT g.*, fx.close_rate, fx.avg_rate, g.nav_end * fx.close_rate AS nav_end_usd
FROM gp_capital_accounts g
JOIN fx_quarter fx USING (currency, period_end);

-- Unrealised holdings from the managers' schedules of investments, mapped to internal company IDs.
CREATE OR REPLACE VIEW stg_gp_holdings AS
SELECT s.fund_id, s.period_end, s.gp_company_id, x.company_id, s.company_name, s.sector, s.currency,
       s.investment_date, s.fund_ownership, s.cost, s.fair_value, s.fair_value * fx.close_rate AS fair_value_usd,
       fx.close_rate, s.revenue_ltm, s.ebitda_ltm, s.net_debt
FROM gp_schedule_of_investments s
LEFT JOIN int_company_xref x USING (fund_id, gp_company_id)
JOIN fx_quarter fx USING (currency, period_end)
WHERE s.status = 'Unrealised';

-- Internal holdings with the company master attached.
CREATE OR REPLACE VIEW stg_int_holdings AS
SELECT h.*, m.company_name, m.sector, m.created_date
FROM int_holdings h
LEFT JOIN int_company_master m USING (fund_id, company_id);

-- Ledger entries with the quarter of their value date.
CREATE OR REPLACE VIEW stg_ledger AS
SELECT *, last_day(date_trunc('quarter', value_date) + INTERVAL 2 MONTH) AS period_end
FROM acct_cash_flows;
