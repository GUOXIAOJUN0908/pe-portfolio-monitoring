"""Run the data quality checks in sql/data_quality.sql and link each failure to the break that explains it."""
from __future__ import annotations

import pandas as pd

from pemon import db

# Which reconciliation finding accounts for a failing check.
EXPLAINED_BY = {
    "statement_received": "Missing manager report",
    "holding_mapped": "Renamed company ID",
    "nav_currency": "Currency mismatch",
    "nav_as_of": "As-of date mismatch",
    "company_name_unique": "Duplicate company record",
    "entry_not_repeated": "Duplicate cash flow booking",
}


def run(con) -> pd.DataFrame:
    rows = []
    for c in db.checks():
        failed = con.execute(c["sql"]).df()
        rows.append(dict(check=c["name"], source=c["source"], rule=c["rule"], failures=len(failed),
                         result="Pass" if failed.empty else "Fail",
                         explained_by=EXPLAINED_BY.get(c["name"], "") if len(failed) else "",
                         failed_rows=failed))
    return pd.DataFrame(rows)
