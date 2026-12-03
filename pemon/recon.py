"""Explain every reconciliation difference and write the exception log.

The SQL in pemon/sql matches the three sources and attaches the evidence each rule needs. Each rule here
tests one explanation against the numbers: it applies only if the explanation accounts for the whole
difference (for example, the internal USD value equals the manager's EUR value, so no FX conversion was
applied). A break that no rule explains is logged as "Unexplained", and the tests require there to be none.
"""
from __future__ import annotations

import pandas as pd

from pemon import db

TEAMS = {
    "data": "Portfolio data team",
    "reference": "Reference data team",
    "accounting": "Fund accounting",
    "reporting": "Portfolio reporting (COO office)",
    "investment": "Investment team",
}
CATEGORIES = {
    #  category: (owner, suggested action, status)
    "Currency mismatch": (TEAMS["data"], "Rebook the quarter's NAV and holdings in the fund's currency at the "
                          "quarter-end rate", "Action needed"),
    "As-of date mismatch": (TEAMS["data"], "Load the quarter's manager statement in place of the rolled-forward "
                            "NAV", "Action needed"),
    "Missing manager report": (TEAMS["reporting"], "Chase the manager; show the NAV as an estimate until the "
                               "statement arrives", "Waiting for manager"),
    "Renamed company ID": (TEAMS["reference"], "Add the manager's new company ID to the cross-reference and "
                           "record the name change", "Action needed"),
    "Duplicate company record": (TEAMS["reference"], "Merge the duplicate record into the original and remove "
                                 "its holdings", "Action needed"),
    "Stale internal valuation": (TEAMS["data"], "Reload the quarter's company valuations from the manager "
                                 "report", "Action needed"),
    "Duplicate cash flow booking": (TEAMS["accounting"], "Reverse the duplicate journal", "Action needed"),
    "Cut-off timing difference": (TEAMS["accounting"], "No correction: the difference reverses in the next "
                                  "quarter", "Cleared"),
    "Stale manager valuation": (TEAMS["investment"], "Ask the manager for valuation support; consider a "
                                "reporting adjustment", "Raise with manager"),
    "Unexplained": (TEAMS["reporting"], "Investigate", "Action needed"),
}
LOG_COLUMNS = ["break_id", "check", "category", "fund_id", "fund_name", "period", "period_end", "item",
               "manager_value_usd", "compared_with", "compared_value_usd", "difference_usd", "lp_impact_usd",
               "explanation", "owner", "action", "status"]


def quarter(d) -> str:
    d = pd.Timestamp(d)
    return f"Q{d.quarter} {d.year}"


def m(v: float) -> str:
    """USD 12.3m style."""
    sign = "-" if v < 0 else ""
    v = abs(v)
    return f"{sign}USD {v / 1e6:,.1f}m" if v >= 1e5 else f"{sign}USD {v / 1e3:,.0f}k"


def local(v: float, ccy: str) -> str:
    sign = "-" if v < 0 else ""
    v = abs(v)
    return f"{sign}{ccy} {v / 1e9:,.2f}bn" if v >= 1e9 else f"{sign}{ccy} {v / 1e6:,.1f}m"


def day(d) -> str:
    d = pd.Timestamp(d)
    return f"{d.day} {d:%b %Y}"


def _row(category, **kw) -> dict:
    owner, action, status = CATEGORIES[category]
    return dict(category=category, owner=owner, action=action, status=status, **kw)


# ---------------------------------------------------------------- fund NAV
def classify_nav(nav: pd.DataFrame) -> list[dict]:
    out = []
    for r in nav[nav.recon_status != "Matched"].itertuples():
        base = dict(check="Fund NAV", fund_id=r.fund_id, period_end=r.period_end, item="Fund NAV (LP share)",
                    manager_value_usd=r.gp_nav_usd, compared_with="Internal system",
                    compared_value_usd=r.int_nav_usd, difference_usd=r.diff_usd)
        q = quarter(r.period_end)
        if r.recon_status == "Manager report missing":
            rolled = r.gp_prev_nav_local + r.acct_calls - r.acct_distributions
            if r.int_source == "Roll-forward estimate" and abs(r.int_nav_local - rolled) <= 1:
                out.append(_row("Missing manager report", **base, lp_impact_usd=float("nan"), explanation=(
                    f"No {q} statement received. The internal NAV of {m(r.int_nav_usd)} is the "
                    f"{quarter(r.int_as_of_date)} statement rolled forward with {q} calls of "
                    f"{local(r.acct_calls, r.fund_currency)} and "
                    + (f"distributions of {local(r.acct_distributions, r.fund_currency)}"
                       if r.acct_distributions else "no distributions")
                    + "; it assumes no valuation change.")))
                continue
        elif (r.int_currency != r.fund_currency and r.fund_currency != "USD"
              and abs(r.int_nav_usd - r.gp_nav_local) <= r.tolerance_usd):
            out.append(_row("Currency mismatch", **base, lp_impact_usd=abs(r.diff_usd), explanation=(
                f"The internal system holds the {r.fund_currency} NAV of {local(r.gp_nav_local, r.fund_currency)} "
                f"as USD, with no conversion. At the {q} closing rate of {r.close_rate:.4f} it is "
                f"{m(r.gp_nav_usd)}, so the internal NAV is understated by {m(-r.diff_usd)}.")))
            continue
        elif (r.recon_status == "Break" and r.int_as_of_date < r.period_end
              and abs(r.int_nav_local - (r.gp_nav_begin + r.gp_contributions - r.gp_distributions)) <= 1):
            change = (r.gp_net_gain_loss - r.gp_management_fees) * r.close_rate
            out.append(_row("As-of date mismatch", **base, lp_impact_usd=abs(r.diff_usd), explanation=(
                f"The internal NAV is as of {day(r.int_as_of_date)}: the "
                f"{quarter(r.int_as_of_date)} statement rolled forward with {q} cash flows. The {q} statement "
                f"has arrived; the difference of {m(r.diff_usd)} is its valuation change net of fees "
                f"({m(change)}) with the sign reversed.")))
            continue
        out.append(_row("Unexplained", **base, lp_impact_usd=abs(r.diff_usd) if pd.notna(r.diff_usd) else None,
                        explanation="No rule explains this difference."))
    return out


# ---------------------------------------------------------------- company valuations
def classify_holdings(h: pd.DataFrame, ids: pd.DataFrame, funds: pd.DataFrame) -> list[dict]:
    h = h.merge(funds[["fund_id", "currency", "lp_ownership"]], on="fund_id", how="left")
    renames = ids[ids.match_type == "Renamed company ID"]
    dups = ids[ids.match_type == "Duplicate company record"]
    out, done = [], set()
    for r in h[h.recon_status != "Matched"].itertuples():
        q = quarter(r.period_end)
        own = r.lp_ownership
        if r.recon_status in ("Manager only", "Internal only"):
            key_col, key = ("gp_company_id", r.gp_company_id) if r.recon_status == "Manager only" \
                else ("company_id", r.int_company_id)
            pair = renames[(renames.fund_id == r.fund_id) & (renames.period_end == r.period_end)
                           & (renames[key_col] == key)]
            if len(pair):
                p = pair.iloc[0]
                if (r.fund_id, r.period_end, p.gp_company_id) in done:
                    continue
                done.add((r.fund_id, r.period_end, p.gp_company_id))
                out.append(_row("Renamed company ID", check="Company valuation", fund_id=r.fund_id,
                                period_end=r.period_end, item=f"{p.manager_name} / {p.internal_name}",
                                manager_value_usd=p.manager_value_usd, compared_with="Internal system",
                                compared_value_usd=p.internal_value_usd,
                                difference_usd=p.internal_value_usd - p.manager_value_usd, lp_impact_usd=0.0,
                                explanation=(
                                    f"The manager reports {p.manager_name} under {p.gp_company_id}, which is not "
                                    f"in the cross-reference, so it does not match internal {p.company_id} "
                                    f"({p.internal_name}). Cost and fair value ({m(p.manager_value_usd)}, fund "
                                    f"level) are identical: one company under two names. Totals are right, but "
                                    f"company-level reporting shows two unmatched items.")))
                continue
            dup = dups[(dups.fund_id == r.fund_id) & (dups.period_end == r.period_end)
                       & (dups.company_id == r.int_company_id)]
            if r.recon_status == "Internal only" and len(dup):
                d = dup.iloc[0]
                out.append(_row("Duplicate company record", check="Company valuation", fund_id=r.fund_id,
                                period_end=r.period_end, item=f"{d.internal_name} ({d.company_id})",
                                manager_value_usd=None, compared_with="Internal system",
                                compared_value_usd=d.internal_value_usd, difference_usd=d.internal_value_usd,
                                lp_impact_usd=d.internal_value_usd * own, explanation=(
                                    f"Internal record {d.company_id} ({d.internal_name}), created "
                                    f"{day(d.created_date)}, repeats {d.twin_company_id} "
                                    f"({d.manager_name}) with the same value, so the company is counted twice. "
                                    f"Internal holdings are overstated by {m(d.internal_value_usd)} at fund level, "
                                    f"{m(d.internal_value_usd * own)} at the LP's share.")))
                continue
        elif r.recon_status == "Break":
            base = dict(check="Company valuation", fund_id=r.fund_id, period_end=r.period_end,
                        item=r.gp_company_name, manager_value_usd=r.gp_fair_value_usd,
                        compared_with="Internal system", compared_value_usd=r.int_fair_value_usd,
                        difference_usd=r.diff_usd, lp_impact_usd=abs(r.diff_usd) * own)
            if r.currency != "USD" and r.int_fx_rate == 1.0 and abs(r.int_fair_value_usd - r.gp_fair_value) <= r.tolerance_usd:
                out.append(_row("Currency mismatch", **base, explanation=(
                    f"Loaded at an FX rate of 1.0: the internal USD value equals the manager's "
                    f"{local(r.gp_fair_value, r.currency)}. At the {q} closing rate it is {m(r.gp_fair_value_usd)}; "
                    f"the same load error as the fund's {q} NAV.")))
                continue
            if (pd.notna(r.int_prev_fair_value) and abs(r.int_fair_value - r.int_prev_fair_value) < 0.01
                    and pd.notna(r.gp_prev_fair_value) and abs(r.gp_fair_value - r.gp_prev_fair_value) >= 0.01):
                out.append(_row("Stale internal valuation", **base, explanation=(
                    f"The internal value is the {quarter(r.int_prev_period)} value carried forward "
                    f"({local(r.int_fair_value, r.currency)}); the manager's {q} value is "
                    f"{local(r.gp_fair_value, r.currency)}. Difference {m(r.diff_usd)} at fund level.")))
                continue
        out.append(_row("Unexplained", check="Company valuation", fund_id=r.fund_id, period_end=r.period_end,
                        item=r.gp_company_name or r.int_company_name, manager_value_usd=r.gp_fair_value_usd,
                        compared_with="Internal system", compared_value_usd=r.int_fair_value_usd,
                        difference_usd=r.diff_usd, lp_impact_usd=None,
                        explanation="No rule explains this difference."))
    return out


# ---------------------------------------------------------------- cash flows
def classify_cash(cash: pd.DataFrame, dups: pd.DataFrame, near: pd.DataFrame) -> list[dict]:
    breaks = cash[cash.recon_status == "Break"]
    out = []
    for r in breaks.itertuples():
        q = quarter(r.period_end)
        base = dict(check="Cash flows", fund_id=r.fund_id, period_end=r.period_end,
                    item=f"{r.flow_type}s in {q}", manager_value_usd=r.gp_amount * r.avg_rate,
                    compared_with="Accounting ledger", compared_value_usd=r.acct_amount * r.avg_rate,
                    difference_usd=r.diff_usd, lp_impact_usd=abs(r.diff_usd))
        d = dups[(dups.fund_id == r.fund_id) & (dups.flow_type == r.flow_type) & (dups.period_end == r.period_end)]
        extra = ((d.entries - 1) * d.amount_local).sum()
        if len(d) and abs(extra - r.diff_local) <= 0.01:
            x = d.iloc[0]
            journals = list(x.journal_ids)
            out.append(_row("Duplicate cash flow booking", **base, explanation=(
                f"'{x.description}' (value date {day(x.value_date)}, "
                f"{local(x.amount_local, x.currency)}) is booked {x.entries} times: {', '.join(journals)}. "
                f"The ledger exceeds the manager's {q} {r.flow_type.lower()}s by exactly one entry "
                f"({m(r.diff_usd)}). Reverse {journals[-1]}.")))
            continue
        twin = breaks[(breaks.fund_id == r.fund_id) & (breaks.flow_type == r.flow_type)
                      & (abs(breaks.diff_local + r.diff_local) <= 0.01)
                      & (abs((breaks.period_end - r.period_end).dt.days) <= 92) & (breaks.period_end != r.period_end)]
        if len(twin):
            t = twin.iloc[0]
            later = max(r.period_end, t.period_end)
            entry = near[(near.fund_id == r.fund_id) & (near.flow_type == r.flow_type)
                         & (abs(near.amount_local - abs(r.diff_local)) <= 0.01) & (near.period_end == later)]
            if len(entry):
                e = entry.iloc[0]
                first, second = sorted([r.period_end, t.period_end])
                out.append(_row("Cut-off timing difference", **base, explanation=(
                    f"'{e.description}' ({local(e.amount_local, e.currency)}, {e.journal_id}) is in the manager's "
                    f"{quarter(first)} statement but value-dated {day(e.value_date)} in the "
                    f"ledger. The ledger is short in {quarter(first)} and long by the same amount in "
                    f"{quarter(second)}; the two quarters net to zero.")))
                continue
        out.append(_row("Unexplained", **base, explanation="No rule explains this difference."))
    return out


# ---------------------------------------------------------------- valuation quality
def classify_stale(stale: pd.DataFrame, funds: pd.DataFrame) -> list[dict]:
    out = []
    own = funds.set_index("fund_id").lp_ownership
    for r in stale.itertuples():
        gap = (r.fair_value - r.implied_fair_value) * r.close_rate
        out.append(_row("Stale manager valuation", check="Valuation review", fund_id=r.fund_id,
                        period_end=r.period_end, item=r.company_name, manager_value_usd=r.fair_value_usd,
                        compared_with="Implied by current EBITDA", compared_value_usd=r.implied_fair_value * r.close_rate,
                        difference_usd=-gap, lp_impact_usd=gap * own[r.fund_id], explanation=(
                            f"Fair value unchanged at {m(r.fair_value_usd)} (fund level) for {r.quarters_unchanged} "
                            f"quarters since {day(r.flat_since)}, while LTM EBITDA moved "
                            f"{r.ebitda_change:+.0%}. At the {quarter(r.flat_since)} multiple of "
                            f"{r.multiple_at_start:.1f}x EBITDA, today's value would be about {m(gap)} lower "
                            f"({m(gap * own[r.fund_id])} at the LP's share). Both sources agree, so this is not a "
                            f"reconciliation break but a valuation question for the manager.")))
    return out


# ---------------------------------------------------------------- all together
def tolerance_summary(nav: pd.DataFrame, h: pd.DataFrame) -> dict:
    """Matched items still differ by small amounts. Recomputing the manager's value with the internal system's
    own FX rate shows the whole difference is the FX rate source."""
    n = nav[nav.recon_status == "Matched"]
    k = h[h.recon_status == "Matched"]
    resid = pd.concat([(n.int_nav_usd - n.gp_nav_local * n.int_fx_rate),
                       (k.int_fair_value_usd - k.gp_fair_value * k.int_fx_rate)]).abs()
    diffs = pd.concat([n.diff_usd, k.diff_usd]).abs()
    rel = pd.concat([n.diff_usd.abs() / n.gp_nav_usd, k.diff_usd.abs() / k.gp_fair_value_usd])
    return dict(matched=len(diffs), nonzero=int((diffs > 0.5).sum()), max_diff_usd=float(diffs.max()),
                max_rel=float(rel.max()), max_residual_usd=float(resid.max()))


def run(con) -> dict:
    funds = db.table(con, "int_funds")
    nav = db.table(con, "rec_nav")
    hold = db.table(con, "rec_holdings")
    ids = db.table(con, "rec_id_matches")
    cash = db.table(con, "rec_cash")
    dups = db.table(con, "ledger_duplicates")
    near = db.table(con, "ledger_near_quarter_end")
    stale = db.table(con, "stale_valuations")

    rows = classify_nav(nav) + classify_holdings(hold, ids, funds) + classify_cash(cash, dups, near) \
        + classify_stale(stale, funds)
    log = pd.DataFrame(rows)
    log = log.merge(funds[["fund_id", "fund_name"]], on="fund_id", how="left")
    order = {"Fund NAV": 0, "Company valuation": 1, "Cash flows": 2, "Valuation review": 3}
    log = log.assign(_o=log.check.map(order)).sort_values(["period_end", "fund_id", "_o", "item"]).drop(columns="_o")
    log["period"] = log.period_end.map(quarter)
    log["break_id"] = [f"EX-{i:03d}" for i in range(1, len(log) + 1)]
    log = log[LOG_COLUMNS].reset_index(drop=True)

    # One issue per root cause. Its LP impact is the largest quarter's total on one check. Where a root cause
    # hits the fund NAV, the NAV figure is used, so the same error in the look-through holdings is not counted
    # again.
    keys = ["category", "fund_id", "fund_name", "owner", "action", "status"]
    li = log.assign(lp_impact_usd=log.lp_impact_usd.abs())
    has_nav = li.groupby(keys, sort=False).check.transform(lambda c: (c == "Fund NAV").any())
    li = li[~has_nav | (li.check == "Fund NAV")]
    impact = (li.groupby(keys + ["period_end", "check"], sort=False, dropna=False).lp_impact_usd.sum(min_count=1)
              .groupby(keys, sort=False, dropna=False).max())
    issues = (log.groupby(keys, sort=False)
              .agg(breaks=("break_id", "size"), first=("period_end", "min"), last=("period_end", "max"))
              .join(impact).reset_index())
    issues["periods"] = [quarter(a) if a == b else f"{quarter(a)} to {quarter(b)}"
                         for a, b in zip(issues["first"], issues["last"])]
    issues = issues.sort_values("first").reset_index(drop=True)

    checked = dict(nav=len(nav), holdings=len(hold), cash=len(cash))
    return dict(log=log, issues=issues, nav=nav, holdings=hold, cash=cash, ids=ids, stale=stale,
                tolerance=tolerance_summary(nav, hold), checked=checked)
