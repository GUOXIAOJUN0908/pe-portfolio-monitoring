"""Portfolio metrics on the reconciled book of record.

NAV comes from the manager statements (rolled forward where a statement is missing); cash comes from the
accounting ledger with the duplicate entry removed (see sql/08_reporting.sql). All figures are the LP's share.

- Paid-in: capital called, including management fees. Distributed: cash returned.
- DPI = distributed / paid-in. RVPI = NAV / paid-in. TVPI = DPI + RVPI.
- Net IRR: XIRR of the LP's dated cash flows, with NAV as a final inflow at the period end.
- Gross MOIC: (realised proceeds + fair value) / cost over the fund's investments, from the manager's schedule
  of investments, before fees and carried interest.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pemon import db

WATCH = dict(value_drop=-0.15, ebitda_drop=-0.15, leverage=6.0)


# ---------------------------------------------------------------- XIRR
def xirr(dates, amounts) -> float:
    """Annual rate r with sum(amount / (1 + r) ** (days / 365)) = 0, found by bisection (as Excel's XIRR)."""
    d = pd.to_datetime(pd.Series(dates)).to_numpy()
    a = np.asarray(amounts, dtype=float)
    if not (a > 0).any() or not (a < 0).any():
        return float("nan")
    t = (d - d.min()) / np.timedelta64(1, "D") / 365.0

    def npv(r):
        return float(np.sum(a / (1.0 + r) ** t))

    lo, hi = -0.9999, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if np.sign(f_lo) == np.sign(f_hi):
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if np.sign(f_mid) == np.sign(f_lo):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return (lo + hi) / 2


def _flows(ledger: pd.DataFrame, nav: float, period_end, col: str):
    """LP cash flows up to period_end (calls negative, distributions positive) plus NAV as a final inflow."""
    f = ledger[ledger.value_date <= period_end]
    amounts = np.where(f.flow_type == "Capital call", -f[col], f[col])
    return list(f.value_date) + [pd.Timestamp(period_end)], list(amounts) + [nav]


# ---------------------------------------------------------------- funds and portfolio
def fund_metrics(con, period_end) -> pd.DataFrame:
    period_end = pd.Timestamp(period_end)
    funds = db.table(con, "int_funds").set_index("fund_id")
    cash = db.table(con, "fund_cash")
    cash = cash[cash.period_end == period_end].set_index("fund_id")
    bridge = db.table(con, "nav_bridge")
    bridge = bridge[bridge.period_end == period_end].set_index("fund_id")
    book = db.table(con, "nav_book")
    book = book[book.period_end == period_end].set_index("fund_id")
    fxq = db.table(con, "fx_quarter")
    close = fxq[fxq.period_end == period_end].set_index("currency").close_rate
    ledger = db.table(con, "ledger_clean")
    moic = gross_moic(con, period_end)

    rows = []
    for fid, f in funds.iterrows():
        led = ledger[ledger.fund_id == fid]
        c, b = cash.loc[fid], bridge.loc[fid]
        rate = close[f.currency]
        nav_usd, nav_local = b.nav_end_usd, book.at[fid, "nav_end"]
        d_usd, a_usd = _flows(led, nav_usd, period_end, "amount_usd")
        d_loc, a_loc = _flows(led, nav_local, period_end, "amount_local")
        rows.append(dict(
            fund_id=fid, fund_name=f.fund_name, manager=f.manager, currency=f.currency, vintage=f.vintage,
            strategy=f.strategy, region=f.region, nav_basis=b.nav_basis,
            commitment_usd=f.commitment * rate, paid_in_usd=c.paid_in_usd, distributed_usd=c.distributed_usd,
            nav_usd=nav_usd, unfunded_usd=max(f.commitment - c.paid_in_local, 0.0) * rate,
            dpi=c.distributed_usd / c.paid_in_usd, rvpi=nav_usd / c.paid_in_usd,
            tvpi=(c.distributed_usd + nav_usd) / c.paid_in_usd,
            tvpi_local=(c.distributed_local + nav_local) / c.paid_in_local,
            irr=xirr(d_usd, a_usd), irr_local=xirr(d_loc, a_loc),
            gross_moic=moic.gross_moic.get(fid, np.nan),
            gross_cost_usd=moic.lp_cost_usd.get(fid, np.nan), gross_value_usd=moic.lp_value_usd.get(fid, np.nan),
            valuation_usd=b.valuation_usd, valuation_pct=b.valuation_usd / b.nav_begin_usd if b.nav_begin_usd else np.nan,
            fx_usd=b.fx_usd, contributions_usd=b.contributions_usd, distributions_usd=-b.distributions_usd,
            nav_begin_usd=b.nav_begin_usd,
        ))
    return pd.DataFrame(rows).set_index("fund_id")


def portfolio_metrics(con, period_end) -> dict:
    period_end = pd.Timestamp(period_end)
    f = fund_metrics(con, period_end)
    ledger = db.table(con, "ledger_clean")
    d, a = _flows(ledger, f.nav_usd.sum(), period_end, "amount_usd")
    paid, dist, nav = f.paid_in_usd.sum(), f.distributed_usd.sum(), f.nav_usd.sum()
    return dict(period_end=period_end, commitment_usd=f.commitment_usd.sum(), paid_in_usd=paid,
                distributed_usd=dist, nav_usd=nav, unfunded_usd=f.unfunded_usd.sum(),
                dpi=dist / paid, rvpi=nav / paid, tvpi=(dist + nav) / paid, irr=xirr(d, a),
                gross_moic=f.gross_value_usd.sum() / f.gross_cost_usd.sum(), funds=f)


def gross_moic(con, period_end) -> pd.DataFrame:
    """Gross MOIC per fund from each fund's latest schedule of investments up to period_end, with the LP's share
    of cost and value in USD at period_end's closing rate so funds can be pooled."""
    return con.execute("""
        WITH latest AS (SELECT fund_id, max(period_end) AS period_end FROM gp_schedule_of_investments
                        WHERE period_end <= ? GROUP BY ALL)
        SELECT s.fund_id,
               (sum(s.realised_proceeds) + sum(s.fair_value)) / sum(s.cost) AS gross_moic,
               sum(s.cost) * any_value(f.lp_ownership) * any_value(fx.close_rate) AS lp_cost_usd,
               (sum(s.realised_proceeds) + sum(s.fair_value)) * any_value(f.lp_ownership)
                   * any_value(fx.close_rate) AS lp_value_usd
        FROM gp_schedule_of_investments s
        JOIN latest USING (fund_id, period_end)
        JOIN int_funds f USING (fund_id)
        JOIN fx_quarter fx ON fx.currency = f.currency AND fx.period_end = ?
        GROUP BY s.fund_id""", [period_end, period_end]).df().set_index("fund_id")


def history(con) -> pd.DataFrame:
    """Portfolio NAV, cash and multiples at each quarter end in the window, with the quarter's bridge."""
    bridge = db.table(con, "nav_bridge").groupby("period_end")[
        ["nav_begin_usd", "contributions_usd", "distributions_usd", "valuation_usd", "fx_usd", "nav_end_usd"]].sum()
    rows = []
    for q in bridge.index:
        p = portfolio_metrics(con, q)
        rows.append(dict(period_end=q, paid_in_usd=p["paid_in_usd"], distributed_usd=p["distributed_usd"],
                         dpi=p["dpi"], tvpi=p["tvpi"], irr=p["irr"]))
    return bridge.join(pd.DataFrame(rows).set_index("period_end"))


# ---------------------------------------------------------------- companies
def companies(con, period_end) -> pd.DataFrame:
    """Unrealised companies at period_end from each fund's latest schedule, with the LP's look-through value and
    the changes that drive the watchlist. A fund without a statement for period_end shows its previous one."""
    period_end = pd.Timestamp(period_end)
    q = con.execute("""
        WITH h AS (
            SELECT s.*, f.lp_ownership, f.fund_name,
                   lag(fair_value) OVER w AS prev_fair_value,
                   lag(ebitda_ltm, 4) OVER w AS ebitda_year_ago,
                   lag(period_end, 4) OVER w AS year_ago_period
            FROM stg_gp_holdings s JOIN int_funds f USING (fund_id)
            WINDOW w AS (PARTITION BY s.fund_id, s.gp_company_id ORDER BY s.period_end)
        ),
        latest AS (SELECT fund_id, max(period_end) AS period_end FROM stg_gp_holdings
                   WHERE period_end <= ? GROUP BY ALL)
        SELECT h.*, fx.close_rate AS report_rate
        FROM h JOIN latest USING (fund_id, period_end)
        JOIN fx_quarter fx ON fx.currency = h.currency AND fx.period_end = ?
    """, [period_end, period_end]).df()
    q["lp_value_usd"] = q.fair_value * q.lp_ownership * q.report_rate
    q["value_change"] = q.fair_value / q.prev_fair_value - 1               # same currency: no FX effect
    q["ebitda_yoy"] = np.where(q.year_ago_period.notna(), q.ebitda_ltm / q.ebitda_year_ago - 1, np.nan)
    q["leverage"] = q.net_debt / q.ebitda_ltm
    q["current"] = q.period_end == period_end
    return q


def sectors(comp: pd.DataFrame) -> pd.DataFrame:
    """Look-through value by sector and the quarter's constant-currency valuation change, for companies held in
    both quarters and reported for the current quarter."""
    both = comp[comp.current & comp.prev_fair_value.notna()]
    chg = both.assign(prev_lp=both.prev_fair_value * both.lp_ownership * both.report_rate) \
        .groupby("sector")[["lp_value_usd", "prev_lp"]].sum()
    s = comp.groupby("sector").agg(lp_value_usd=("lp_value_usd", "sum"), companies=("gp_company_id", "size"))
    s["share"] = s.lp_value_usd / s.lp_value_usd.sum()
    s["value_change"] = chg.lp_value_usd / chg.prev_lp - 1
    s["value_change_usd"] = chg.lp_value_usd - chg.prev_lp
    return s.sort_values("lp_value_usd", ascending=False)


def watchlist(comp: pd.DataFrame, stale: pd.DataFrame) -> pd.DataFrame:
    stale_ids = set(stale.gp_company_id)
    rows = []
    for r in comp.itertuples():
        flags = []
        if pd.notna(r.value_change) and r.value_change <= WATCH["value_drop"]:
            flags.append(f"Value {r.value_change:+.0%} in the quarter")
        if pd.notna(r.ebitda_yoy) and r.ebitda_yoy <= WATCH["ebitda_drop"]:
            flags.append(f"EBITDA {r.ebitda_yoy:+.0%} year on year")
        if r.leverage >= WATCH["leverage"]:
            flags.append(f"Leverage {r.leverage:.1f}x EBITDA")
        if r.gp_company_id in stale_ids:
            flags.append("Value unchanged while EBITDA fell")
        if flags:
            rows.append(dict(company=r.company_name, fund_id=r.fund_id, fund_name=r.fund_name, sector=r.sector,
                             lp_value_usd=r.lp_value_usd, value_change=r.value_change, ebitda_yoy=r.ebitda_yoy,
                             leverage=r.leverage, as_of=r.period_end, flags="; ".join(flags)))
    cols = ["company", "fund_id", "fund_name", "sector", "lp_value_usd", "value_change", "ebitda_yoy", "leverage",
            "as_of", "flags"]
    return pd.DataFrame(rows, columns=cols).sort_values("lp_value_usd", ascending=False).reset_index(drop=True)
