"""The simulated sources are deterministic, the right size, and clean where nothing was planted."""
import pandas as pd

import pe_data as data


def test_same_seed_same_data(result):
    tables, truth = data.generate()
    for name in ("gp_capital_accounts", "gp_schedule_of_investments", "int_holdings", "acct_cash_flows"):
        pd.testing.assert_frame_equal(tables[name], result["tables"][name])
    assert truth == result["truth"]


def test_portfolio_shape(result):
    t = result["tables"]
    assert t["int_funds"].fund_id.nunique() == 10 and t["int_funds"].manager_id.nunique() == 10
    assert t["int_company_xref"].company_id.nunique() == 60
    assert set(t["gp_schedule_of_investments"].sector) == set(data.SECTORS)
    assert t["gp_capital_accounts"].period_end.nunique() == 8
    assert len(t["gp_capital_accounts"]) == 10 * 8 - 1                    # one report missing
    assert t["acct_cash_flows"].value_date.min() < pd.Timestamp("2017-01-01")   # ledger since inception


def test_manager_statements_roll_forward(result):
    g = result["tables"]["gp_capital_accounts"].sort_values(["fund_id", "period_end"])
    recomputed = g.nav_begin + g.contributions - g.distributions - g.management_fees + g.net_gain_loss
    assert (recomputed - g.nav_end).abs().max() < 0.01
    prev = g.groupby("fund_id").nav_end.shift()
    assert ((g.nav_begin - prev).abs().dropna() < 0.01).all()


def test_fx_and_ledger_sane(result):
    t = result["tables"]
    assert (t["fx_rates"].usd_per_unit > 0).all()
    led = t["acct_cash_flows"]
    assert (led.amount_local > 0).all() and led.journal_id.is_unique
    assert ((led.amount_usd - led.amount_local * led.fx_rate).abs() <= 0.01).all()
    assert (led.booked_date >= led.value_date).all()
