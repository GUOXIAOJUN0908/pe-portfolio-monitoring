-- Ledger evidence for cash breaks.

-- Entries that repeat another entry: same fund, flow type, description, value date and amount.
CREATE OR REPLACE TABLE ledger_duplicates AS
SELECT fund_id, flow_type, description, value_date, currency, amount_local,
       last_day(date_trunc('quarter', value_date) + INTERVAL 2 MONTH) AS period_end,
       count(*) AS entries,
       list(journal_id ORDER BY booked_date, journal_id) AS journal_ids,
       list(booked_date ORDER BY booked_date, journal_id) AS booked_dates
FROM acct_cash_flows
GROUP BY ALL
HAVING count(*) > 1;

-- Entries value-dated within seven days of a quarter end, either side: candidates for cut-off differences.
CREATE OR REPLACE TABLE ledger_near_quarter_end AS
WITH d AS (
    SELECT *,
           last_day(date_trunc('quarter', value_date) + INTERVAL 2 MONTH) AS period_end,
           CAST(date_trunc('quarter', value_date) - INTERVAL 1 DAY AS DATE) AS prev_period_end
    FROM acct_cash_flows
)
SELECT journal_id, fund_id, flow_type, description, value_date, booked_date, amount_local, currency,
       period_end, prev_period_end,
       date_diff('day', prev_period_end, value_date) AS days_after_prev_quarter_end,
       date_diff('day', value_date, period_end) AS days_before_quarter_end
FROM d
WHERE date_diff('day', prev_period_end, value_date) <= 7 OR date_diff('day', value_date, period_end) <= 7;
