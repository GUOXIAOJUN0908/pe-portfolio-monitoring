"""The data quality checks fail exactly where a problem was planted, and pass everywhere else."""
from pemon import quality


def test_failing_checks_are_the_planted_ones(result):
    dq = result["dq"].set_index("check")
    failing = set(dq.index[dq.result == "Fail"])
    assert failing == set(quality.EXPLAINED_BY)
    assert dq.loc[list(failing), "explained_by"].ne("").all()


def test_failing_rows_point_at_the_plants(result):
    dq = result["dq"].set_index("check").failed_rows
    truth = result["truth"]
    missing = dq["statement_received"]
    assert list(zip(missing.fund_id, missing.period_end.astype(str))) == \
        [(truth["missing_report"][0]["fund_id"], truth["missing_report"][0]["period_end"])]
    assert set(dq["holding_mapped"].gp_company_id) == {truth["renamed_company"]["new_gp_id"]}
    assert len(dq["holding_mapped"]) == len(truth["renamed_company"]["periods"])
    assert set(dq["nav_currency"].fund_id) == {truth["currency_mismatch"][0]["fund_id"]}
    assert set(dq["nav_as_of"].fund_id) == {truth["asof_mismatch"][0]["fund_id"]}
    dup = truth["duplicate_company"]
    assert set(dq["company_name_unique"].company_ids.iloc[0]) == {dup["company_id"], dup["duplicate_id"]}
    assert set(dq["entry_not_repeated"].journal_ids.iloc[0]) == set(truth["duplicate_cash"]["journal_ids"])
