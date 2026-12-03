-- Data quality checks on the raw sources. Each query returns the rows that fail; an empty result is a pass.
-- Format: "-- check: <name> | <source> | <rule>" followed by one query.

-- check: statement_unique | Manager reports | One statement per fund and quarter
SELECT fund_id, period_end, count(*) AS statements
FROM gp_capital_accounts GROUP BY ALL HAVING count(*) > 1;

-- check: statement_adds_up | Manager reports | Closing NAV = opening + contributions - distributions - fees + gains
SELECT fund_id, period_end, nav_end,
       nav_begin + contributions - distributions - management_fees + net_gain_loss AS recomputed
FROM gp_capital_accounts
WHERE abs(nav_end - (nav_begin + contributions - distributions - management_fees + net_gain_loss)) > 0.01;

-- check: statement_rolls_forward | Manager reports | Opening NAV equals the previous quarter's closing NAV
SELECT fund_id, period_end, nav_begin, prev_nav_end
FROM (SELECT *, lag(nav_end) OVER (PARTITION BY fund_id ORDER BY period_end) AS prev_nav_end
      FROM gp_capital_accounts)
WHERE prev_nav_end IS NOT NULL AND abs(nav_begin - prev_nav_end) > 0.01;

-- check: statement_received | Manager reports | Every fund has a statement for every quarter since first close
SELECT f.fund_id, q.period_end
FROM int_funds f
CROSS JOIN (SELECT DISTINCT period_end FROM int_fund_nav) q
LEFT JOIN gp_capital_accounts g ON g.fund_id = f.fund_id AND g.period_end = q.period_end
WHERE q.period_end >= f.first_close AND g.fund_id IS NULL;

-- check: holding_mapped | Manager reports | Every unrealised company has an internal ID in the cross-reference
SELECT s.fund_id, s.period_end, s.gp_company_id, s.company_name
FROM gp_schedule_of_investments s
LEFT JOIN int_company_xref x USING (fund_id, gp_company_id)
WHERE s.status = 'Unrealised' AND x.company_id IS NULL;

-- check: values_not_negative | Manager reports | Fair values, cost and NAV are not negative
SELECT fund_id, period_end, gp_company_id AS item, fair_value AS value
FROM gp_schedule_of_investments WHERE fair_value < 0 OR cost < 0
UNION ALL
SELECT fund_id, period_end, 'NAV', nav_end FROM gp_capital_accounts WHERE nav_end < 0;

-- check: nav_currency | Internal system | Internal NAV is held in the fund's currency
SELECT n.fund_id, n.period_end, n.currency AS nav_currency, f.currency AS fund_currency
FROM int_fund_nav n JOIN int_funds f USING (fund_id)
WHERE n.currency <> f.currency;

-- check: nav_as_of | Internal system | Internal NAV is as of the period end, unless flagged as an estimate
SELECT fund_id, period_end, as_of_date, source
FROM int_fund_nav
WHERE as_of_date <> period_end AND source <> 'Roll-forward estimate';

-- check: nav_usd_consistent | Internal system | USD NAV = local NAV x stored FX rate
SELECT fund_id, period_end, nav_local, fx_rate, nav_usd
FROM int_fund_nav WHERE abs(nav_usd - nav_local * fx_rate) > 1;

-- check: company_name_unique | Internal system | One company record per normalised name within a fund
SELECT fund_id, norm_name(company_name) AS normalised_name, list(company_id) AS company_ids
FROM int_company_master GROUP BY ALL HAVING count(*) > 1;

-- check: holding_unique | Internal system | One holding per company and quarter
SELECT fund_id, period_end, company_id, count(*) AS rows
FROM int_holdings GROUP BY ALL HAVING count(*) > 1;

-- check: journal_unique | Accounting ledger | Journal IDs are unique
SELECT journal_id, count(*) AS rows FROM acct_cash_flows GROUP BY ALL HAVING count(*) > 1;

-- check: entry_not_repeated | Accounting ledger | No entry repeats another (fund, type, description, value date, amount)
SELECT fund_id, flow_type, description, value_date, amount_local, list(journal_id) AS journal_ids
FROM acct_cash_flows GROUP BY fund_id, flow_type, description, value_date, amount_local HAVING count(*) > 1;

-- check: amount_positive | Accounting ledger | Amounts and FX rates are positive; booked on or after value date
SELECT journal_id, amount_local, fx_rate, value_date, booked_date
FROM acct_cash_flows WHERE amount_local <= 0 OR fx_rate <= 0 OR booked_date < value_date;

-- check: usd_consistent | Accounting ledger | USD amount = local amount x FX rate
SELECT journal_id, amount_local, fx_rate, amount_usd
FROM acct_cash_flows WHERE abs(amount_usd - amount_local * fx_rate) > 0.01;

-- check: quarter_ends | All sources | Period ends are calendar quarter ends
SELECT 'gp_capital_accounts' AS source_table, period_end FROM gp_capital_accounts
WHERE period_end <> last_day(date_trunc('quarter', period_end) + INTERVAL 2 MONTH)
UNION ALL
SELECT 'int_fund_nav', period_end FROM int_fund_nav
WHERE period_end <> last_day(date_trunc('quarter', period_end) + INTERVAL 2 MONTH);
