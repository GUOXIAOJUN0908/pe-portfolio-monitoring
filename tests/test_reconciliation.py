"""Every break is found, explained, owned, and cleared by its suggested fix; look-alikes are not flagged."""
import pandas as pd

import pe_data as data
from pemon import db, recon


def _expected(truth):
    e = {("Currency mismatch", truth["currency_mismatch"][0]["fund_id"], truth["currency_mismatch"][0]["period_end"]),
         ("As-of date mismatch", truth["asof_mismatch"][0]["fund_id"], truth["asof_mismatch"][0]["period_end"]),
         ("Missing manager report", truth["missing_report"][0]["fund_id"], truth["missing_report"][0]["period_end"]),
         ("Stale internal valuation", truth["stale_internal"]["fund_id"], truth["stale_internal"]["period_end"]),
         ("Duplicate cash flow booking", truth["duplicate_cash"]["fund_id"], "2025-06-30"),
         ("Cut-off timing difference", truth["cutoff"]["fund_id"], "2025-12-31"),
         ("Cut-off timing difference", truth["cutoff"]["fund_id"], "2026-03-31"),
         ("Stale manager valuation", truth["stale_manager"]["fund_id"], "2026-09-30")}
    e |= {("Renamed company ID", truth["renamed_company"]["fund_id"], p) for p in truth["renamed_company"]["periods"]}
    e |= {("Duplicate company record", truth["duplicate_company"]["fund_id"], p)
          for p in truth["duplicate_company"]["periods"]}
    return e


def test_every_break_is_explained_and_owned(result):
    log = result["rec"]["log"]
    assert (log.category != "Unexplained").all()
    for col in ("explanation", "owner", "action", "status"):
        assert log[col].str.len().gt(10 if col == "explanation" else 3).all()
    assert log.break_id.is_unique


def test_planted_problems_found_and_nothing_else(result):
    log = result["rec"]["log"]
    found = set(zip(log.category, log.fund_id, log.period_end.dt.strftime("%Y-%m-%d")))
    assert found == _expected(result["truth"])


def test_explanations_name_the_evidence(result):
    log, truth = result["rec"]["log"], result["truth"]
    text = " ".join(log.explanation)
    assert all(j in text for j in truth["duplicate_cash"]["journal_ids"])
    assert truth["cutoff"]["journal_id"] in text
    assert truth["renamed_company"]["new_gp_id"] in text and truth["duplicate_company"]["duplicate_id"] in text
    assert set(result["rec"]["stale"].gp_company_id) == {truth["stale_manager"]["gp_company_id"]}


def test_explanations_account_for_the_whole_difference(result):
    nav = result["rec"]["nav"].set_index(["fund_id", "period_end"])
    t = result["truth"]
    cur = nav.loc[(t["currency_mismatch"][0]["fund_id"], pd.Timestamp(t["currency_mismatch"][0]["period_end"]))]
    assert abs(cur.int_nav_usd - cur.gp_nav_local) < 1                      # EUR amount stored as USD
    asof = nav.loc[(t["asof_mismatch"][0]["fund_id"], pd.Timestamp(t["asof_mismatch"][0]["period_end"]))]
    assert abs(asof.diff_usd + (asof.gp_net_gain_loss - asof.gp_management_fees) * asof.close_rate) < 1
    cash = result["rec"]["cash"]
    cut = cash[(cash.fund_id == t["cutoff"]["fund_id"]) & (cash.recon_status == "Break")]
    assert abs(cut.diff_local.sum()) < 0.01                                 # the cut-off nets to zero


def test_differences_within_tolerance_are_fx_rate_source(result):
    tol = result["rec"]["tolerance"]
    assert tol["nonzero"] > 0 and tol["max_rel"] < 0.0005
    assert tol["max_residual_usd"] < 1


def test_suggested_fixes_clear_the_breaks(result, tmp_path):
    """Apply each 'Action needed' fix to the sources and reconcile again: only the items that wait on a manager
    (missing report, valuation question) and the self-clearing cut-off remain."""
    t = {k: v.copy() for k, v in result["tables"].items()}
    truth = result["truth"]
    fx = t["fx_rates"]

    def close(ccy, period_end):
        r = fx[(fx.currency == ccy) & (fx.rate_date <= pd.Timestamp(period_end))]
        return r.sort_values("rate_date").usd_per_unit.iloc[-1]

    nav, hold = t["int_fund_nav"], t["int_holdings"]
    f, p = truth["currency_mismatch"][0]["fund_id"], pd.Timestamp(truth["currency_mismatch"][0]["period_end"])
    rate = close("EUR", p)
    m = (nav.fund_id == f) & (nav.period_end == p)
    nav.loc[m, ["currency", "fx_rate"]] = ["EUR", rate]
    nav.loc[m, "nav_usd"] = nav.loc[m, "nav_local"] * rate
    h = (hold.fund_id == f) & (hold.period_end == p)
    hold.loc[h, "fx_rate"] = rate
    hold.loc[h, "fair_value_usd"] = hold.loc[h, "fair_value_local"] * rate

    gp = t["gp_capital_accounts"].set_index(["fund_id", "period_end"])
    f, p = truth["asof_mismatch"][0]["fund_id"], pd.Timestamp(truth["asof_mismatch"][0]["period_end"])
    m = (nav.fund_id == f) & (nav.period_end == p)
    nav.loc[m, "nav_local"] = gp.loc[(f, p), "nav_end"]
    nav.loc[m, "nav_usd"] = nav.loc[m, "nav_local"] * nav.loc[m, "fx_rate"]
    nav.loc[m, "as_of_date"] = p

    rn = truth["renamed_company"]
    t["int_company_xref"] = pd.concat([t["int_company_xref"], pd.DataFrame(
        [dict(gp_company_id=rn["new_gp_id"], fund_id=rn["fund_id"], company_id=rn["company_id"])])])

    dup = truth["duplicate_company"]["duplicate_id"]
    t["int_company_master"] = t["int_company_master"][t["int_company_master"].company_id != dup]
    hold = hold[hold.company_id != dup].copy()

    si = truth["stale_internal"]
    soi = t["gp_schedule_of_investments"].merge(t["int_company_xref"], on=["fund_id", "gp_company_id"])
    soi = soi.set_index(["fund_id", "period_end", "company_id"]).fair_value
    h = (hold.fund_id == si["fund_id"]) & (hold.period_end == pd.Timestamp(si["period_end"]))
    hold.loc[h, "fair_value_local"] = [soi.loc[(r.fund_id, r.period_end, r.company_id)] for r in hold[h].itertuples()]
    hold.loc[h, "fair_value_usd"] = hold.loc[h, "fair_value_local"] * hold.loc[h, "fx_rate"]
    t["int_holdings"] = hold

    t["acct_cash_flows"] = t["acct_cash_flows"][t["acct_cash_flows"].journal_id != truth["duplicate_cash"]["journal_ids"][-1]]

    data.write(t, truth, tmp_path)
    after = recon.run(db.connect(tmp_path))["log"]
    assert set(after.category) == {"Missing manager report", "Stale manager valuation", "Cut-off timing difference"}


def test_look_alikes_are_not_flagged(result):
    con = result["con"]
    # New investments held at cost while EBITDA moves: flat for 3+ quarters, inside their first year.
    held_at_cost = con.execute("""
        WITH h AS (SELECT *, count(*) OVER (PARTITION BY fund_id, gp_company_id, fair_value) AS flat_quarters,
                          max(ebitda_ltm) OVER (PARTITION BY fund_id, gp_company_id, fair_value)
                        / min(ebitda_ltm) OVER (PARTITION BY fund_id, gp_company_id, fair_value) - 1 AS ebitda_move
                   FROM stg_gp_holdings)
        SELECT DISTINCT gp_company_id FROM h
        WHERE fair_value = cost AND flat_quarters >= 4 AND ebitda_move >= 0.10""").df().gp_company_id
    assert len(held_at_cost) >= 2
    assert not set(held_at_cost) & set(result["rec"]["stale"].gp_company_id)
    # Identical management fee amounts in successive quarters are not duplicates.
    led = result["tables"]["acct_cash_flows"]
    fees = led[led.category == "Management fee"].groupby(["fund_id", "amount_local"]).size()
    assert (fees > 1).sum() > 10
    assert len(db.table(con, "ledger_duplicates")) == 1
    # Large valuation moves that both sources agree on are not breaks.
    agreed = result["rec"]["holdings"]
    agreed = agreed[(agreed.recon_status == "Matched")
                    & ((agreed.gp_fair_value / agreed.gp_prev_fair_value - 1).abs() >= 0.25)]
    assert len(agreed) >= 1
