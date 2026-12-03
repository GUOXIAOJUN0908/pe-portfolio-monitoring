"""Load the source extracts into an in-memory DuckDB database and run the SQL in pemon/sql."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

SQL = Path(__file__).resolve().parent / "sql"
SOURCE_TABLES = ["gp_capital_accounts", "gp_schedule_of_investments", "int_funds", "int_company_master",
                 "int_company_xref", "int_fund_nav", "int_holdings", "acct_cash_flows", "fx_rates"]


def connect(sources: Path) -> duckdb.DuckDBPyConnection:
    """Each source CSV becomes a view, then the numbered SQL files run in order."""
    con = duckdb.connect()
    for name in SOURCE_TABLES:
        path = str(Path(sources) / f"{name}.csv").replace("'", "''")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_csv('{path}', header = true)")
    for f in sorted(SQL.glob("[0-9][0-9]_*.sql")):
        con.execute(f.read_text(encoding="utf-8"))
    return con


def table(con, name: str) -> pd.DataFrame:
    return con.execute(f"SELECT * FROM {name}").df()


def checks() -> list[dict]:
    """Parse sql/data_quality.sql into named checks."""
    text = (SQL / "data_quality.sql").read_text(encoding="utf-8")
    out = []
    for block in re.split(r"^-- check: ", text, flags=re.M)[1:]:
        header, query = block.split("\n", 1)
        name, source, rule = (s.strip() for s in header.split("|"))
        out.append(dict(name=name, source=source, rule=rule, sql=query.strip().rstrip(";")))
    return out
