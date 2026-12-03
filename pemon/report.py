"""Rebuild everything and write the quarterly portfolio update.

    python -m pemon   ->  data/sources/*.csv, reports/quarterly_portfolio_update.md, reports/exception_log.csv,
                          reports/data_quality.csv, reports/results.json, reports/figures/*.png

Steps: simulate the three sources (pe_data) -> load them into DuckDB and run the SQL in pemon/sql ->
data quality checks (pemon/quality) -> explain every break (pemon/recon) -> metrics on the reconciled book of
record (pemon/metrics) -> figures -> fill reports/report_template.md. The commentary is rule-based: each
sentence is picked and filled by code from the numbers, so it changes when the data does.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

import pe_data as data
from pemon import charts, db, quality, recon
from pemon import metrics as mt

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"


# ---------------------------------------------------------------- formatting
def usd(v, d=1) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "n/a"
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1e9:
        return f"{sign}USD {v / 1e9:,.2f}bn"
    return f"{sign}USD {v / 1e6:,.{d}f}m"


def signed(v, d=1) -> str:
    return ("+" if v >= 0 else "-") + usd(abs(v), d)


def pct(v, d=1, sign=False) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "n/a"
    return f"{v * 100:+.{d}f}%" if sign else f"{v * 100:.{d}f}%"


def x(v) -> str:
    return "n/a" if v is None or math.isnan(v) else f"{v:.2f}x"


def table(header, rows, align=None) -> str:
    align = align or ["---"] + ["--:"] * (len(header) - 1)
    out = ["| " + " | ".join(header) + " |", "|" + "|".join(align) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def listing(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, pd.Timestamp):
        return str(o.date())
    if hasattr(o, "item"):
        o = o.item()
    if isinstance(o, float):
        return None if math.isnan(o) else round(o, 6)
    return o


def short_name(name: str) -> str:
    """Company name without its legal suffix, for prose."""
    for s in sorted(set(data.LEGAL_SUFFIX.values()), key=len, reverse=True):
        if name.endswith(" " + s):
            return name[: -len(s) - 1]
    return name


# ---------------------------------------------------------------- pipeline
def run(draw: bool = True, sources: Path = data.SOURCES) -> dict:
    tables, truth = data.generate()
    data.write(tables, truth, sources)
    con = db.connect(sources)
    dq = quality.run(con)
    rec = recon.run(con)

    q_now = data.REPORT_QUARTER.end_time.normalize()
    q_prev = (data.REPORT_QUARTER - 1).end_time.normalize()
    now = mt.portfolio_metrics(con, q_now)
    prev = mt.portfolio_metrics(con, q_prev)
    hist = mt.history(con)
    comp = mt.companies(con, q_now)
    sect = mt.sectors(comp)
    watch = mt.watchlist(comp, rec["stale"])
    bridge = hist.loc[q_now]
    ledger = db.table(con, "ledger_clean")
    fxq = db.table(con, "fx_quarter")

    if draw:
        FIGURES.mkdir(parents=True, exist_ok=True)
        labels = [recon.quarter(q) for q in hist.index]
        charts.nav_bridge(bridge.to_dict(), recon.quarter(q_now), FIGURES / "nav_bridge.png")
        charts.nav_history(hist, labels, FIGURES / "nav_history.png")
        charts.fund_performance(now["funds"], FIGURES / "fund_performance.png")
        charts.sector_exposure(sect, recon.quarter(q_now), FIGURES / "sector_exposure.png")
        charts.breaks_by_cause(rec["issues"], FIGURES / "reconciliation_breaks.png")

    return dict(tables=tables, truth=truth, con=con, dq=dq, rec=rec, now=now, prev=prev, history=hist,
                companies=comp, sectors=sect, watchlist=watch, bridge=bridge, ledger=ledger, fxq=fxq,
                q_now=q_now, q_prev=q_prev)


# ---------------------------------------------------------------- commentary rules
def nav_sentence(b, q: str) -> str:
    """Name the movements in order of size, split into what added and what took away."""
    move = b.nav_end_usd / b.nav_begin_usd - 1
    parts = {"valuations": b.valuation_usd, "distributions": b.distributions_usd,
             "capital calls": b.contributions_usd, "FX translation": b.fx_usd}
    up = sorted([(k, v) for k, v in parts.items() if v > 0], key=lambda kv: -kv[1])
    down = sorted([(k, v) for k, v in parts.items() if v < 0], key=lambda kv: kv[1])
    verb = "rose" if move >= 0 else "fell"
    text = f"Portfolio NAV {verb} {pct(abs(move))} in {q} to **{usd(b.nav_end_usd, 0)}**."
    if up:
        added = listing([f"{k} added {usd(v)}" for k, v in up])
        text += " " + added[0].upper() + added[1:] + ";"
    if down:
        text += " " + listing([f"{k} took out {usd(-v)}" for k, v in down]) + "."
    return text.replace(";.", ".")


def cash_sentence(r) -> tuple[str, dict]:
    q_now = r["q_now"]
    led = r["ledger"]
    led = led[led.value_date.dt.to_period("Q") == q_now.to_period("Q")]
    dist = led[led.flow_type == "Distribution"]
    calls = led[led.flow_type == "Capital call"]
    funds = r["now"]["funds"]
    d_total, c_total = dist.amount_usd.sum(), calls.amount_usd.sum()
    fee_share = calls.loc[calls.category == "Management fee", "amount_usd"].sum() / c_total if c_total else 0
    out = {}
    if len(dist):
        top = dist.sort_values("amount_usd").iloc[-1]
        company = short_name(top.description.replace("Sale of ", ""))
        share = top.amount_usd / d_total
        src = (f"almost all from the sale of {company} ({top.fund_id})" if share >= 0.9
               else f"the largest from the sale of {company} ({top.fund_id}, {pct(share, 0)})")
        text = f"Distributions of {usd(d_total)}, {src}."
        out.update(top_exit=company, top_exit_fund=top.fund_id)
    else:
        text = "No distributions this quarter."
    call_desc = "all management fees" if fee_share > 0.99 else f"{pct(fee_share, 0)} of it management fees"
    text += f" Capital calls were {usd(c_total)}, {call_desc}"
    net = d_total - c_total
    text += f", so the LP received a net {usd(net)}." if net >= 0 else f", so the LP paid in a net {usd(-net)}."
    hist = r["history"]
    rank = (-hist.distributions_usd).rank(ascending=False).loc[q_now]
    if len(dist):
        text += (" That is the most in the eight quarters." if rank == 1 else
                 f" Distributions over the last four quarters total {usd(-hist.distributions_usd.iloc[-4:].sum())}.")
    out["text"] = text
    out["unfunded"] = funds.unfunded_usd.sum()
    return text, out


def fund_movers(r) -> str:
    f = r["now"]["funds"]
    f = f[f.nav_basis == "Manager statement"].sort_values("valuation_pct")
    comp = r["companies"]
    comp = comp[comp.current & comp.prev_fair_value.notna()].copy()
    comp["lp_change"] = (comp.fair_value - comp.prev_fair_value) * comp.lp_ownership * comp.report_rate

    def lead(fid):
        c = comp[comp.fund_id == fid].sort_values("lp_change")
        if c.empty:
            return ""
        top = c.iloc[-1] if f.at[fid, "valuation_pct"] >= 0 else c.iloc[0]
        return f" ({short_name(top.company_name)} {pct(top.value_change, 0, sign=True)})"

    best = f.iloc[-2:][::-1]
    worst = f.iloc[:2]
    b_txt = listing([f"{fid} {f.at[fid, 'fund_name']}, {pct(v, 1, sign=True)}{lead(fid)}"
                     for fid, v in best.valuation_pct.items()])
    w_txt = listing([f"{fid} {f.at[fid, 'fund_name']}, {pct(v, 1, sign=True)}{lead(fid)}"
                     for fid, v in worst.valuation_pct.items() if v < 0])
    text = f"Largest valuation gains: {b_txt}."
    if w_txt:
        text += f" Declines: {w_txt}."
    return text


def fx_sentence(r) -> str:
    fxq = r["fxq"]
    rates = fxq.pivot(index="period_end", columns="currency", values="close_rate")
    chg = rates.loc[r["q_now"]] / rates.loc[r["q_prev"]] - 1
    f = r["now"]["funds"]
    by_ccy = f.groupby("currency").fx_usd.sum()
    moves = [f"{c} {pct(chg[c], 1, sign=True)}" for c in ("EUR", "GBP", "JPY")]
    biggest = by_ccy.drop("USD", errors="ignore").abs().idxmax()
    return (f"Against the USD in the quarter: {listing(moves)}. FX translation was {signed(by_ccy.sum())}, "
            f"mostly from {biggest} funds ({signed(by_ccy[biggest])}).")


def sector_sentence(r) -> str:
    s = r["sectors"].dropna(subset=["value_change"]).sort_values("value_change")
    up = s[s.value_change > 0].iloc[::-1]
    down = s[s.value_change < 0]
    text = ""
    if len(up):
        text += "Gains were led by " + listing([f"{k} ({pct(v, 1, sign=True)})" for k, v in up.value_change.iloc[:2].items()]) + "."
    if len(down):
        w = down.index[0]
        comp = r["companies"]
        c = comp[comp.current & (comp.sector == w)].sort_values("value_change")
        why = ""
        if len(c) and c.value_change.iloc[0] <= mt.WATCH["value_drop"]:
            why = (f", mostly a {pct(-c.value_change.iloc[0], 0)} markdown of {short_name(c.company_name.iloc[0])} "
                   f"({c.fund_id.iloc[0]})")
        text += f" {w} fell {pct(-down.value_change.iloc[0])}{why}."
    top = r["sectors"].index[0]
    text += (f" {top} is the largest exposure at {pct(r['sectors'].share.iloc[0], 0)} of look-through value; "
             f"the top two sectors hold {pct(r['sectors'].share.iloc[:2].sum(), 0)}.")
    return text.strip()


def watch_sentence(r) -> str:
    w = r["watchlist"]
    if w.empty:
        return "No company meets a watchlist rule this quarter."
    nav = r["now"]["nav_usd"]
    stale = r["rec"]["stale"]
    text = (f"{len(w)} {'company is' if len(w) == 1 else 'companies are'} on the watchlist, "
            f"{usd(w.lp_value_usd.sum())} of look-through value ({pct(w.lp_value_usd.sum() / nav)} of NAV).")
    if len(stale):
        s = stale.iloc[0]
        log = r["rec"]["log"]
        lp_gap = log.loc[(log.category == "Stale manager valuation") & (log.item == s.company_name),
                         "lp_impact_usd"].iloc[0]
        text += (f" {short_name(s.company_name)} ({s.fund_id}) has been held at the same value for "
                 f"{s.quarters_unchanged} quarters while EBITDA fell {pct(-s.ebitda_change, 0)}; at its earlier "
                 f"multiple it would be about {usd(lp_gap)} lower at our share. We will ask the manager for "
                 f"valuation support.")
    return text


def data_sentence(r) -> str:
    rec = r["rec"]
    issues, log = rec["issues"], rec["log"]
    funds = r["now"]["funds"]
    est = funds[funds.nav_basis != "Manager statement"]
    n_funds = len(funds)
    text = f"{n_funds - len(est)} of {n_funds} manager reports received by {data.DATA_CUTOFF.day} {data.DATA_CUTOFF:%b %Y}"
    if len(est):
        e = est.iloc[0]
        text += (f"; {est.index[0]} {e.fund_name} is a roll-forward estimate ({usd(e.nav_usd)}, "
                 f"{pct(e.nav_usd / funds.nav_usd.sum())} of NAV)")
    breaks = log[log.check != "Valuation review"]
    causes = issues[issues.category != "Stale manager valuation"]
    unexplained = int((log.category == "Unexplained").sum())
    fix = causes[causes.status == "Action needed"]
    worst = fix.sort_values("lp_impact_usd").iloc[-1]
    n_val = int((issues.category == "Stale manager valuation").sum())
    text += (f". Reconciling eight quarters across the three systems found **{len(breaks)} breaks from "
             f"{len(causes)} root causes, {'all explained' if unexplained == 0 else f'{unexplained} unexplained'}**"
             + (f", plus {n_val} valuation question for a manager" if n_val else "") + ". "
             f"{len(fix)} need a correction; the largest is a {worst.category[0].lower() + worst.category[1:]} in {worst.fund_id} "
             f"({worst.periods}, {usd(worst.lp_impact_usd)} at our share).")
    return text


def next_steps(r) -> str:
    """One line per owner with open items, from the issue list."""
    issues = r["rec"]["issues"]
    open_ = issues[issues.status != "Cleared"]
    lines = []
    for owner, g in open_.groupby("owner", sort=False):
        items = listing([f"{c.category[0].lower() + c.category[1:]} ({c.fund_id}, {c.periods})" for c in g.itertuples()])
        lines.append(f"- **{owner}:** {items}.")
    return "\n".join(lines)


# ---------------------------------------------------------------- tables
def kpi_table(now, prev, q_now, q_prev) -> str:
    rows = []
    for name, key, kind in [("NAV", "nav_usd", "usd"), ("Paid-in capital", "paid_in_usd", "usd"),
                            ("Distributed", "distributed_usd", "usd"), ("Unfunded commitments", "unfunded_usd", "usd"),
                            ("DPI", "dpi", "x"), ("RVPI", "rvpi", "x"), ("TVPI", "tvpi", "x"),
                            ("Net IRR since first close", "irr", "pct")]:
        a, b = prev[key], now[key]
        if kind == "usd":
            rows.append((name, usd(a), usd(b), pct(b / a - 1, 1, sign=True)))
        elif kind == "x":
            rows.append((name, x(a), x(b), f"{b - a:+.2f}x"))
        else:
            rows.append((name, pct(a), pct(b), f"{(b - a) * 100:+.1f} pts"))
    return table(["", recon.quarter(q_prev), recon.quarter(q_now), "Change"], rows)


def mn(v) -> str:
    """USD millions with one decimal, no negative zero."""
    v = round(v / 1e6, 1)
    return f"{v + 0.0:,.1f}"


def bridge_table(f) -> str:
    rows = []
    for fid, r in f.sort_values("valuation_usd", ascending=False).iterrows():
        est = " (est.)" if r.nav_basis != "Manager statement" else ""
        rows.append((f"{fid} {r.fund_name}{est}", mn(r.nav_begin_usd), mn(r.contributions_usd),
                     mn(-r.distributions_usd), mn(r.valuation_usd), mn(r.fx_usd), mn(r.nav_usd),
                     pct(r.valuation_pct, 1, sign=True)))
    t = f.sum(numeric_only=True)
    rows.append(("**Portfolio**", f"**{mn(t.nav_begin_usd)}**", f"**{mn(t.contributions_usd)}**",
                 f"**{mn(-t.distributions_usd)}**", f"**{mn(t.valuation_usd)}**", f"**{mn(t.fx_usd)}**",
                 f"**{mn(t.nav_usd)}**", f"**{pct(t.valuation_usd / t.nav_begin_usd, 1, sign=True)}**"))
    return table(["Fund", "Opening", "Calls", "Distributions", "Valuation", "FX", "Closing", "Valuation %"], rows)


def fund_table(f) -> str:
    rows = []
    for fid, r in f.sort_values("tvpi", ascending=False).iterrows():
        est = "*" if r.nav_basis != "Manager statement" else ""
        loc = x(r.tvpi_local) if r.currency != "USD" else "same"
        rows.append((f"{fid} {r.fund_name}", r.vintage, r.currency, f"{r.paid_in_usd / 1e6:,.0f}",
                     f"{r.distributed_usd / 1e6:,.0f}", f"{r.nav_usd / 1e6:,.0f}{est}", x(r.dpi), x(r.tvpi),
                     pct(r.irr), x(r.gross_moic), loc))
    return table(["Fund", "Vintage", "Ccy", "Paid-in", "Distributed", "NAV", "DPI", "TVPI", "Net IRR",
                  "Gross MOIC", "TVPI in fund ccy"], rows, ["---", "--:", ":-:"] + ["--:"] * 8)


def watch_table(w, q_now) -> str:
    rows = []
    for r in w.itertuples():
        asof = "" if pd.Timestamp(r.as_of) == q_now else f" (as of {recon.quarter(r.as_of)})"
        qoq = "0%" if abs(r.value_change) < 0.005 else pct(r.value_change, 0, sign=True)
        rows.append((short_name(r.company), r.fund_id, r.sector, usd(r.lp_value_usd), qoq,
                     pct(r.ebitda_yoy, 0, sign=True), f"{r.leverage:.1f}x", r.flags + asof))
    return table(["Company", "Fund", "Sector", "Look-through", "Value QoQ", "EBITDA YoY", "Net debt / EBITDA",
                  "Why it is here"], rows, ["---", ":-:", "---", "--:", "--:", "--:", "--:", "---"])


def issue_table(issues) -> str:
    rows = []
    for r in issues.itertuples():
        impact = ("estimate" if math.isnan(r.lp_impact_usd)
                  else "nil" if r.lp_impact_usd < 1 else usd(r.lp_impact_usd))
        rows.append((r.category, r.fund_id, r.periods, r.breaks, impact, r.owner, r.action, r.status))
    return table(["Root cause", "Fund", "Quarters", "Breaks", "LP impact", "Suggested owner", "Action", "Status"],
                 rows, ["---", ":-:", "---", "--:", "--:", "---", "---", "---"])


def dq_table(dq) -> str:
    rows = [(f"`{r.check}`", r.source, r.rule, r.failures, r.result, r.explained_by or "")
            for r in dq.itertuples()]
    return table(["Check", "Source", "Rule", "Failing rows", "Result", "Explained by"], rows,
                 ["---", "---", "---", "--:", ":-:", "---"])


def key_breaks(r) -> str:
    """One line per root cause, from the first break of each, in the log's own words."""
    log = r["rec"]["log"]
    lines = []
    for cat, g in log.groupby("category", sort=False):
        e = g.iloc[0]
        lines.append(f"- **{cat}** ({e.fund_id}, {e.period}): {e.explanation}")
    return "\n".join(lines)


# ---------------------------------------------------------------- context
def context(r: dict) -> dict:
    now, prev = r["now"], r["prev"]
    f = now["funds"]
    q_now, q_prev = r["q_now"], r["q_prev"]
    qn, qp = recon.quarter(q_now), recon.quarter(q_prev)
    b = r["bridge"]
    cash_text, cash = cash_sentence(r)
    rec = r["rec"]
    tol = rec["tolerance"]
    dq = r["dq"]
    nonusd = f[f.currency != "USD"].assign(fx_gap=lambda d: d.tvpi - d.tvpi_local).sort_values("fx_gap")
    fx_fund = nonusd.iloc[-1]
    top3 = f.sort_values("nav_usd", ascending=False).iloc[:3]
    sources = r["tables"]
    return {
        "quarter": qn, "prev_quarter": qp,
        "period_end": f"{q_now.day} {q_now:%B %Y}",
        "cutoff": f"{data.DATA_CUTOFF.day} {data.DATA_CUTOFF:%B %Y}",
        "n_funds": len(f), "n_managers": f.manager.nunique(),
        "n_companies": sources["int_company_xref"].company_id.nunique(),
        "n_unrealised": len(r["companies"]),
        "nav_sentence": nav_sentence(b, qn),
        "tvpi": x(now["tvpi"]), "tvpi_prev": x(prev["tvpi"]), "dpi": x(now["dpi"]), "dpi_prev": x(prev["dpi"]),
        "irr": pct(now["irr"]), "irr_prev": pct(prev["irr"]),
        "cash_sentence": cash_text,
        "unfunded": usd(cash["unfunded"]), "commitments": usd(now["commitment_usd"]),
        "movers_sentence": fund_movers(r),
        "fx_sentence": fx_sentence(r),
        "sector_sentence": sector_sentence(r),
        "watch_sentence": watch_sentence(r),
        "data_sentence": data_sentence(r),
        "kpi_table": kpi_table(now, prev, q_now, q_prev),
        "bridge_table": bridge_table(f),
        "fund_table": fund_table(f),
        "gross_moic": x(now["gross_moic"]), "net_tvpi": x(now["tvpi"]),
        "next_steps": next_steps(r),
        "fx_fund": f"{fx_fund.name} {fx_fund.fund_name}", "fx_fund_ccy": fx_fund.currency,
        "fx_fund_tvpi": x(fx_fund.tvpi), "fx_fund_tvpi_local": x(fx_fund.tvpi_local),
        "top3_share": pct(top3.nav_usd.sum() / f.nav_usd.sum(), 0),
        "top3": listing([str(i) for i in top3.index]),
        "watch_table": watch_table(r["watchlist"], q_now) if len(r["watchlist"]) else "_None this quarter._",
        "value_drop": pct(-mt.WATCH["value_drop"], 0), "ebitda_drop": pct(-mt.WATCH["ebitda_drop"], 0),
        "leverage_limit": f"{mt.WATCH['leverage']:.1f}x",
        "issue_table": issue_table(rec["issues"]),
        "key_breaks": key_breaks(r),
        "n_nav": rec["checked"]["nav"], "n_holdings": rec["checked"]["holdings"], "n_cash": rec["checked"]["cash"],
        "n_matched": tol["matched"], "n_nonzero": tol["nonzero"], "max_tol_diff": f"USD {tol['max_diff_usd']:,.0f}",
        "max_tol_rel": f"{tol['max_rel'] * 100:.3f}%", "max_residual": f"USD {tol['max_residual_usd']:,.2f}",
        "n_checks": len(dq), "n_failed": int((dq.result == "Fail").sum()),
        "dq_table": dq_table(dq),
        "rows_gp_cap": len(sources["gp_capital_accounts"]), "rows_gp_soi": len(sources["gp_schedule_of_investments"]),
        "rows_int_nav": len(sources["int_fund_nav"]), "rows_int_hold": len(sources["int_holdings"]),
        "rows_ledger": len(sources["acct_cash_flows"]),
    }


def results_json(r: dict) -> dict:
    now = r["now"]
    f = now["funds"]
    return clean({
        "period_end": r["q_now"],
        "portfolio": {k: v for k, v in now.items() if k not in ("funds", "period_end")},
        "previous_quarter": {k: v for k, v in r["prev"].items() if k not in ("funds", "period_end")},
        "nav_bridge": r["bridge"].to_dict(),
        "funds": f[["fund_name", "currency", "nav_basis", "paid_in_usd", "distributed_usd", "nav_usd", "dpi", "rvpi",
                    "tvpi", "tvpi_local", "irr", "irr_local", "gross_moic", "valuation_pct"]].to_dict(orient="index"),
        "sectors": r["sectors"].to_dict(orient="index"),
        "watchlist": r["watchlist"].drop(columns="as_of").to_dict(orient="records"),
        "reconciliation": {
            "breaks": int((r["rec"]["log"].check != "Valuation review").sum()),
            "unexplained": int((r["rec"]["log"].category == "Unexplained").sum()),
            "issues": r["rec"]["issues"].drop(columns=["first", "last"]).to_dict(orient="records"),
            "within_tolerance": r["rec"]["tolerance"],
        },
        "data_quality": r["dq"].drop(columns="failed_rows").to_dict(orient="records"),
    })


def main():
    r = run(draw=True)
    template = (REPORTS / "report_template.md").read_text(encoding="utf-8")
    (REPORTS / "quarterly_portfolio_update.md").write_text(template.format_map(context(r)), encoding="utf-8")
    log = r["rec"]["log"].copy()
    log["period_end"] = log.period_end.dt.strftime("%Y-%m-%d")
    log.round(2).to_csv(REPORTS / "exception_log.csv", index=False)
    r["dq"].drop(columns="failed_rows").to_csv(REPORTS / "data_quality.csv", index=False)
    (REPORTS / "results.json").write_text(json.dumps(results_json(r), indent=2), encoding="utf-8")
    print(f"Wrote {REPORTS / 'quarterly_portfolio_update.md'}, exception_log.csv ({len(log)} rows) "
          f"and {len(list(FIGURES.glob('*.png')))} figures")
