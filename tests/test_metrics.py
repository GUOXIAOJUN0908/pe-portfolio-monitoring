"""Metrics are computed correctly on the reconciled book of record."""
import numpy as np
import pandas as pd

from pemon import db
from pemon import metrics as mt


def test_xirr_matches_excel_documentation_example():
    dates = ["2008-01-01", "2008-03-01", "2008-10-30", "2009-02-15", "2009-04-01"]
    amounts = [-10000, 2750, 4250, 3250, 2750]
    assert abs(mt.xirr(dates, amounts) - 0.373362535) < 1e-6


def test_xirr_simple_cases():
    assert abs(mt.xirr(["2025-01-01", "2026-01-01"], [-100, 110]) - 0.10) < 1e-9
    assert np.isnan(mt.xirr(["2025-01-01", "2026-01-01"], [100, 110]))


def test_multiples_add_up(result):
    for p in (result["now"], result["prev"]):
        f = p["funds"]
        assert np.allclose(f.tvpi, f.dpi + f.rvpi)
        assert abs(p["tvpi"] - p["dpi"] - p["rvpi"]) < 1e-12
        assert np.isclose(p["nav_usd"], f.nav_usd.sum())
    assert 0 < result["now"]["irr"] < 0.4
    assert result["now"]["funds"].irr.notna().all()


def test_nav_bridge_closes_and_chains(result):
    b = db.table(result["con"], "nav_bridge").sort_values(["fund_id", "period_end"])
    total = b.nav_begin_usd + b.contributions_usd + b.distributions_usd + b.valuation_usd + b.fx_usd
    assert np.allclose(total, b.nav_end_usd, atol=0.01)
    prev_end = b.groupby("fund_id").nav_end_usd.shift()
    assert np.allclose(b.nav_begin_usd[prev_end.notna()], prev_end.dropna(), atol=0.01)
    assert (b.loc[b.currency == "USD", "fx_usd"].abs() < 0.01).all()


def test_cash_metrics_exclude_the_duplicate_entry(result):
    led = result["tables"]["acct_cash_flows"]
    dup = result["truth"]["duplicate_cash"]["journal_ids"][-1]
    f = result["now"]["funds"]
    clean = led[led.journal_id != dup]
    dist = clean[clean.flow_type == "Distribution"].groupby("fund_id").amount_usd.sum()
    paid = clean[clean.flow_type == "Capital call"].groupby("fund_id").amount_usd.sum()
    assert np.allclose(f.distributed_usd, dist.reindex(f.index).fillna(0))
    assert np.allclose(f.paid_in_usd, paid.reindex(f.index))


def test_missing_report_is_rolled_forward(result):
    t = result["truth"]["missing_report"][0]
    book = db.table(result["con"], "nav_book").set_index(["fund_id", "period_end"])
    now, prev = pd.Timestamp(t["period_end"]), pd.Timestamp(t["period_end"]) - pd.offsets.QuarterEnd()
    row = book.loc[(t["fund_id"], now)]
    led = db.table(result["con"], "ledger_clean")
    q = led[(led.fund_id == t["fund_id"]) & (led.period_end == now)]
    calls = q.loc[q.flow_type == "Capital call", "amount_local"].sum()
    dists = q.loc[q.flow_type == "Distribution", "amount_local"].sum()
    assert row.nav_basis == "Roll-forward estimate"
    assert abs(row.nav_end - (book.loc[(t["fund_id"], prev), "nav_end"] + calls - dists)) < 0.01


def test_gross_moic_above_net_tvpi(result):
    f = result["now"]["funds"]
    assert (f.gross_moic >= f.tvpi - 1e-9).all()       # fees and carry only ever reduce the LP's multiple
