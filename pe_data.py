"""Simulated private equity fund portfolio, seen through three source systems, with known problems planted.

    python pe_data.py      ->  data/sources/*.csv and data/truth.json

Harbourline Capital (fictional) is a limited partner (LP) in 10 private equity funds, one per fund manager.
The funds have invested in 60 portfolio companies across five sectors. The simulation runs quarter by quarter
from 2016, and the three sources hold what an LP's portfolio reporting team would see:

1. Fund manager quarterly reports, 8 quarters (Q4 2024 to Q3 2026), in the fund's currency:
   - the LP's capital account: opening NAV, contributions, distributions, fees, gains and closing NAV;
   - the schedule of investments: each company's cost, fair value, realised proceeds and operating KPIs.
2. The internal portfolio system, same 8 quarters, in USD: fund NAVs and company valuations loaded from the
   manager reports, a company master and a manager-ID cross-reference.
3. The accounting ledger since each fund's first close: capital calls and distributions with value dates.

Reference data: daily FX rates (USD per unit of currency).

Planted problems, written to data/truth.json so the reconciliation can be checked against them:

| Problem | Where |
|---|---|
| Currency mismatch: a EUR NAV keyed into the internal system as USD | F07, Q2 2026 |
| As-of date mismatch: internal NAV still based on the previous quarter's statement | F02, Q1 2026 |
| Cut-off: a call due 31 Dec 2025 that settled, and was booked, on 2 Jan 2026 | F06, Q4 2025 / Q1 2026 |
| Renamed company: the manager changed the company's name and ID; the cross-reference was not updated | F03, from Q3 2025 |
| Duplicate company record in the internal master, valued twice | F08, from Q1 2026 |
| Stale internal valuations: last quarter's values carried forward | F09, Q4 2025 |
| Stale manager valuation: fair value held flat for four quarters while EBITDA fell | F06, from Q4 2025 |
| Missing quarter: the manager's Q3 2026 report has not arrived | F04, Q3 2026 |
| Cash flow booked twice in the ledger | F01, Q2 2025 |

The data also contains look-alikes that a careless rule would flag: new investments held at cost for their
first year (flat values, moving KPIs), identical management fee calls in successive quarters, FX rate source
differences that stay within tolerance, and real valuation swings that both sources agree on.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 11
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SOURCES = DATA / "sources"

FIRST_QUARTER = pd.Period("2016Q1", "Q")
QUARTERS = pd.period_range("2024Q4", "2026Q3", freq="Q")          # reporting window, 8 quarters
REPORT_QUARTER = QUARTERS[-1]
ALL_QUARTERS = pd.period_range(FIRST_QUARTER, REPORT_QUARTER, freq="Q")
DATA_CUTOFF = pd.Timestamp("2026-11-30")                          # manager reports received by this date
BDAYS = pd.bdate_range("2015-12-31", REPORT_QUARTER.end_time.normalize())

SECTORS = ["Healthcare", "Consumer", "Financial Services", "Technology", "Industrials"]
SECTOR_PARAMS = {             # annual EBITDA growth, EBITDA margin, entry EV/EBITDA
    "Healthcare": dict(growth=0.08, margin=0.22, multiple=14.0),
    "Consumer": dict(growth=0.05, margin=0.15, multiple=11.0),
    "Financial Services": dict(growth=0.09, margin=0.30, multiple=12.0),
    "Technology": dict(growth=0.15, margin=0.25, multiple=17.0),
    "Industrials": dict(growth=0.06, margin=0.14, multiple=9.5),
}
# Market-wide moves in sector multiples inside the window (log change), on top of random quarterly noise.
SECTOR_STORY = {
    "Technology": {"2025Q1": -0.10, "2025Q2": -0.05, "2026Q2": 0.05, "2026Q3": 0.07},
    "Consumer": {"2026Q2": -0.03, "2026Q3": -0.04},
    "Healthcare": {"2026Q3": -0.02},
    "Financial Services": {"2026Q3": 0.03},
}

CARRY = 0.20                  # carried interest on gains, deal by deal
FEE_INVESTMENT_PERIOD = 0.0175  # a year, on commitments, first five years
FEE_AFTER = 0.0125            # a year, on cost of unrealised investments
INVESTMENT_YEARS = 5
HELD_AT_COST = 4              # quarter-ends a new investment is held at cost
COMPANIES_PER_FUND = 6

#  fund_id, manager_id, manager, short, fund name, currency, vintage, strategy, region, fund size (m), LP commitment (m)
FUNDS = pd.DataFrame([
    ("F01", "M01", "Alder Ridge Capital", "ARC", "Alder Ridge Europe III", "EUR", 2017, "Buyout", "Europe", 1800, 200),
    ("F02", "M02", "Kestrel Growth Partners", "KGP", "Kestrel Growth Fund II", "USD", 2019, "Growth", "North America", 1200, 150),
    ("F03", "M03", "Granite Peak Capital", "GPC", "Granite Peak Partners V", "USD", 2018, "Buyout", "North America", 3000, 300),
    ("F04", "M04", "Lanternfield Partners", "LFP", "Lanternfield Asia Fund III", "USD", 2020, "Growth", "Asia", 1500, 200),
    ("F05", "M05", "Copperleaf Equity", "CLE", "Copperleaf Capital Partners IV", "USD", 2016, "Buyout", "North America", 2500, 250),
    ("F06", "M06", "Ironbark Capital", "IBC", "Ironbark Healthcare Fund II", "USD", 2021, "Buyout", "North America", 1400, 200),
    ("F07", "M07", "Saltmarsh Partners", "SMP", "Saltmarsh European Mid-Market II", "EUR", 2021, "Buyout", "Europe", 900, 150),
    ("F08", "M08", "Tidewater Capital", "TWC", "Tidewater UK Fund VI", "GBP", 2019, "Buyout", "United Kingdom", 1100, 120),
    ("F09", "M09", "Marrowstone Partners", "MSP", "Marrowstone Japan Fund II", "JPY", 2022, "Buyout", "Japan", 150000, 25000),
    ("F10", "M10", "Quillfeather Ventures", "QFV", "Quillfeather Technology Growth I", "USD", 2023, "Growth", "Global", 800, 150),
], columns=["fund_id", "manager_id", "manager", "short", "fund_name", "currency", "vintage", "strategy", "region",
            "fund_size_m", "commitment_m"])
SECTOR_FOCUS = {"F06": "Healthcare", "F10": "Technology"}

REGION_COUNTRIES = {
    "North America": ["United States"] * 4 + ["Canada"],
    "Europe": ["Germany", "France", "Netherlands", "Spain", "Italy"],
    "United Kingdom": ["United Kingdom"],
    "Asia": ["Singapore", "India", "Vietnam", "Malaysia"],
    "Japan": ["Japan"],
    "Global": ["United States", "United States", "Israel", "United Kingdom"],
}
LEGAL_SUFFIX = {"United States": "Inc.", "Canada": "Inc.", "Germany": "GmbH", "France": "SAS", "Netherlands": "B.V.",
                "Spain": "S.L.", "Italy": "S.p.A.", "United Kingdom": "Ltd", "Singapore": "Pte. Ltd.",
                "India": "Pvt. Ltd.", "Vietnam": "JSC", "Malaysia": "Sdn. Bhd.", "Japan": "K.K.", "Israel": "Ltd"}
NAME_PREFIXES = [
    "Aster", "Ashgrove", "Bramble", "Cobalt", "Corvid", "Dovetail", "Driftwood", "Dunmore", "Elmstead", "Emberly",
    "Fernhill", "Foxglove", "Galloway", "Greystone", "Harrowgate", "Hollins", "Ivorygate", "Juniper", "Kestwick",
    "Kingsmere", "Lumen", "Marlow", "Meridian", "Nettlefield", "Northgate", "Oakhurst", "Orchid", "Pemberton",
    "Pinecrest", "Quayside", "Redfern", "Rowan", "Sable", "Silverbirch", "Tamarind", "Umber", "Upland", "Valecrest",
    "Verity", "Westbrook", "Willowmere", "Yarrow", "Zephyr", "Alba", "Coralline", "Dewpoint", "Eastwick",
    "Fairhaven", "Glenmore", "Halcyon", "Ironwood", "Jadestone", "Kelpie", "Moorland", "Nimbus", "Oriel", "Pallas",
    "Rookwood", "Saltire", "Tern", "Vesper", "Wren",
]
SECTOR_NOUNS = {
    "Healthcare": ["Diagnostics", "Health Services", "Dental Group", "Medical Devices", "Pharma Services",
                   "Care Homes", "Biologics", "Vision Care"],
    "Consumer": ["Foods", "Retail", "Leisure", "Beverages", "Home", "Pet Care", "Apparel", "Fitness"],
    "Financial Services": ["Payments", "Insurance Services", "Wealth", "Lending", "Fund Services", "Credit",
                           "Brokerage", "Remittance"],
    "Technology": ["Software", "Cloud", "Analytics", "Cyber", "Data Systems", "Labs", "Networks", "Robotics"],
    "Industrials": ["Engineering", "Components", "Industrial Services", "Automation", "Fluid Systems", "Testing",
                    "Rail Services", "Coatings"],
}

# Planted companies: (fund, slot) -> fixed attributes.
PLANTED_COMPANIES = {
    ("F03", 1): dict(name="Calder Logistics Inc.", sector="Industrials", country="United States", no_exit=True),
    ("F06", 1): dict(name="Brightwater Clinics Inc.", sector="Healthcare", country="United States", no_exit=True),
    ("F06", 5): dict(inv_date="2025-12-31", no_exit=True),
    ("F07", 2): dict(name="Larkspur Brands SAS", sector="Consumer", country="France", no_exit=True),
    ("F08", 3): dict(name="Thornbury Packaging Ltd", sector="Industrials", country="United Kingdom", no_exit=True),
    ("F01", 2): dict(exit_q="2025Q2"),
    ("F05", 5): dict(exit_q="2026Q3"),
}
RENAMED = dict(fund_id="F03", slot=1, new_name="CalderOne Supply Chain Inc.", from_q="2025Q3")
DUPLICATE_RECORD = dict(fund_id="F08", slot=3, name="THORNBURY PACKAGING LIMITED", from_q="2026Q1")
STALE_MANAGER = dict(fund_id="F06", slot=1, from_q="2025Q4")
COMPANY_STORY = {          # (fund, slot) -> quarter -> (EBITDA shock, multiple shock), log changes
    ("F06", 1): {q: (-0.09, 0.0) for q in ("2025Q4", "2026Q1", "2026Q2", "2026Q3")},
    ("F07", 2): {"2026Q3": (-0.22, -0.10)},
}
CURRENCY_MISMATCH = dict(fund_id="F07", period="2026Q2")
ASOF_MISMATCH = dict(fund_id="F02", period="2026Q1")
STALE_INTERNAL = dict(fund_id="F09", period="2025Q4")
MISSING_REPORT = dict(fund_id="F04", period="2026Q3")
DUPLICATE_CASH = dict(fund_id="F01", period="2025Q2")
CUTOFF = dict(fund_id="F06", slot=5, value_date="2026-01-02")


# ---------------------------------------------------------------- helpers
def _qend(q: pd.Period) -> pd.Timestamp:
    return q.end_time.normalize()


def _close_bday(q: pd.Period) -> pd.Timestamp:
    return BDAYS[BDAYS <= _qend(q)].max()


def _bday_in(rng, q: pd.Period, months: int = 3) -> pd.Timestamp:
    start = q.start_time.normalize()
    days = BDAYS[(BDAYS >= start) & (BDAYS < start + pd.DateOffset(months=months))]
    return days[rng.integers(len(days))]


def _add_bdays(d: pd.Timestamp, n: int) -> pd.Timestamp:
    return d + pd.offsets.BDay(n) if n else d


def _fx(rng) -> pd.DataFrame:
    """Daily USD per unit of currency: mean-reverting log random walks."""
    spec = {"EUR": (1.09, 1.12, 0.07), "GBP": (1.47, 1.30, 0.08), "JPY": (1 / 120, 1 / 140, 0.10)}
    dt = 1 / 252
    frames = []
    for ccy, (start, anchor, vol) in spec.items():
        x, path = np.log(start), []
        for _ in BDAYS:
            path.append(x)
            x += 0.6 * (np.log(anchor) - x) * dt + vol * np.sqrt(dt) * rng.normal()
        frames.append(pd.DataFrame({"rate_date": BDAYS, "currency": ccy, "usd_per_unit": np.round(np.exp(path), 8)}))
    return pd.concat(frames, ignore_index=True)


def _sector_factors(rng) -> dict:
    out = {}
    for s in SECTORS:
        shocks = rng.normal(0, 0.025, len(ALL_QUARTERS))
        out[s] = {q: v + SECTOR_STORY.get(s, {}).get(str(q), 0.0) for q, v in zip(ALL_QUARTERS, shocks)}
    return out


# ---------------------------------------------------------------- companies
def _company_path(rng, sector, strategy, cost, inv_q, end_q, factor, story):
    """Quarter-end EBITDA, revenue, net debt and model fair value (fund's stake) from investment to end_q."""
    p = SECTOR_PARAMS[sector]
    buyout = strategy == "Buyout"
    stake = rng.uniform(0.55, 0.90) if buyout else rng.uniform(0.12, 0.35)
    lev0 = rng.uniform(3.5, 5.5) if buyout else rng.uniform(0.0, 1.0)
    m0 = p["multiple"] * np.exp(rng.normal(0, 0.10))
    equity0 = cost / stake
    e0 = equity0 / (m0 - lev0)
    nd0 = lev0 * e0
    margin = p["margin"] * np.exp(rng.normal(0, 0.15))
    quality = rng.normal(0, 0.012)
    e, logm, path = e0, np.log(m0), {}
    for k, q in enumerate(pd.period_range(inv_q, end_q, freq="Q")):
        shock_e, shock_m = story.get(str(q), (0.0, 0.0))
        if k:
            e *= np.exp(p["growth"] / 4 + quality + rng.normal(0, 0.035) + shock_e)
            logm += factor[sector][q] + rng.normal(0, 0.015) + 0.05 * (np.log(p["multiple"]) - logm) + shock_m
        nd = nd0 * max(0.3, 1 - 0.025 * k) * (np.exp(rng.normal(0, 0.03)) if k else 1.0)
        equity = max(np.exp(logm) * e - nd, 0.05 * equity0)
        path[q] = dict(ebitda=e, revenue=e / margin, net_debt=nd, fv_model=stake * equity)
    return stake, path


def _companies(rng, factor) -> pd.DataFrame:
    prefixes = [p for p in NAME_PREFIXES if p not in ("Calder", "Brightwater", "Larkspur", "Thornbury")]
    prefixes = list(rng.permutation(prefixes))
    rows = []
    for f in FUNDS.itertuples():
        size = f.fund_size_m * 1e6
        first_q = pd.Period(f"{f.vintage}Q1", "Q")
        span = min(18, (pd.Period("2026Q2", "Q") - first_q).n)
        weights = rng.dirichlet(np.full(COMPANIES_PER_FUND, 4.0))
        for k in range(COMPANIES_PER_FUND):
            plant = PLANTED_COMPANIES.get((f.fund_id, k), {})
            sector = plant.get("sector") or SECTOR_FOCUS.get(f.fund_id) or SECTORS[rng.integers(len(SECTORS))]
            country = plant.get("country") or REGION_COUNTRIES[f.region][rng.integers(len(REGION_COUNTRIES[f.region]))]
            if "name" in plant:
                name = plant["name"]
            else:
                nouns = SECTOR_NOUNS[sector]
                name = f"{prefixes.pop()} {nouns[rng.integers(len(nouns))]} {LEGAL_SUFFIX[country]}"
            inv_q = min(first_q + 1 + round(k * span / COMPANIES_PER_FUND) + int(rng.integers(0, 2)),
                        pd.Period("2026Q2", "Q"))
            inv_date = _bday_in(rng, inv_q)
            if "inv_date" in plant:
                inv_date = pd.Timestamp(plant["inv_date"])
                inv_q = inv_date.to_period("Q")
            hold = int(rng.integers(16, 31))
            exit_q = inv_q + hold
            if "exit_q" in plant:
                exit_q = pd.Period(plant["exit_q"], "Q")
            if plant.get("no_exit") or exit_q > REPORT_QUARTER:
                exit_q = None
            cost = round(size * 0.85 * weights[k], 2)
            end_q = (exit_q - 1) if exit_q is not None else REPORT_QUARTER
            stake, path = _company_path(rng, sector, f.strategy, cost, inv_q, end_q, factor,
                                        COMPANY_STORY.get((f.fund_id, k), {}))
            exit_date = proceeds = None
            if exit_q is not None:
                exit_date = _bday_in(rng, exit_q, months=2)
                proceeds = round(path[exit_q - 1]["fv_model"] * rng.uniform(1.05, 1.30), 2)
            rows.append(dict(fund_id=f.fund_id, slot=k, name=name, sector=sector, country=country,
                             inv_q=inv_q, inv_date=inv_date, exit_q=exit_q, exit_date=exit_date, cost=cost,
                             proceeds=proceeds, stake=round(stake, 4), path=path))
    return pd.DataFrame(rows)


def _reported_fv(c, q: pd.Period) -> float:
    """Fair value in the manager's report: at cost for the first year, then the model value, except where the
    manager has held a value flat (planted)."""
    if (q - c.inv_q).n < HELD_AT_COST:
        return c.cost
    if (c.fund_id, c.slot) == (STALE_MANAGER["fund_id"], STALE_MANAGER["slot"]):
        frozen = pd.Period(STALE_MANAGER["from_q"], "Q")
        if q >= frozen:
            return round(c.path[frozen - 1]["fv_model"], 2)
    return round(c.path[q]["fv_model"], 2)


def _exited(c) -> bool:
    return c.exit_q is not None and not pd.isna(c.exit_q)


def _held(c, q: pd.Period) -> bool:
    return c.inv_q <= q and (not _exited(c) or c.exit_q > q)


# ---------------------------------------------------------------- generate
def generate(seed: int = SEED):
    rng = np.random.default_rng(seed)
    fx = _fx(rng)
    factor = _sector_factors(rng)
    comps = _companies(rng, factor)
    funds = FUNDS.copy()
    funds["fund_size"] = funds.fund_size_m * 1e6
    funds["commitment"] = funds.commitment_m * 1e6
    funds["lp_ownership"] = funds.commitment / funds.fund_size
    fx_daily = fx.pivot(index="rate_date", columns="currency", values="usd_per_unit")
    fx_daily["USD"] = 1.0

    # ---- fund-level NAV and LP cash flows, quarter by quarter since first close
    lp_nav, flows = {}, []
    for f in funds.itertuples():
        cs = comps[comps.fund_id == f.fund_id]
        first_q = pd.Period(f"{f.vintage}Q1", "Q")
        own = f.lp_ownership
        for q in ALL_QUARTERS[ALL_QUARTERS >= first_q]:
            held = [c for c in cs.itertuples() if _held(c, q)]
            nav = sum(fv - CARRY * max(0.0, fv - c.cost) for c in held for fv in [_reported_fv(c, q)])
            if held:
                nav += 0.002 * f.fund_size * rng.uniform(-1, 1)          # cash and working capital
            lp_nav[(f.fund_id, q)] = round(own * nav, 2)
            # management fee, called early in the quarter
            if (q - first_q).n < 4 * INVESTMENT_YEARS:
                fee = FEE_INVESTMENT_PERIOD / 4 * f.fund_size
            else:
                fee = FEE_AFTER / 4 * sum(c.cost for c in cs.itertuples() if c.inv_q < q and _held(c, q - 1))
            due = _add_bdays(q.start_time.normalize(), 9)
            flows.append(dict(fund_id=f.fund_id, flow_type="Capital call", category="Management fee",
                              description=f"Management fee Q{q.quarter} {q.year}", due_date=due,
                              amount_local=round(own * fee, 2)))
        for c in cs.itertuples():
            flows.append(dict(fund_id=f.fund_id, flow_type="Capital call", category="Investment",
                              description=f"Investment in {c.name}", due_date=c.inv_date,
                              amount_local=round(own * c.cost, 2)))
            if _exited(c):
                carry = CARRY * max(0.0, c.proceeds - c.cost)
                flows.append(dict(fund_id=f.fund_id, flow_type="Distribution", category="Exit proceeds",
                                  description=f"Sale of {c.name}", due_date=_add_bdays(c.exit_date, 10),
                                  amount_local=round(own * (c.proceeds - carry), 2)))
    flows = pd.DataFrame(flows)
    flows["value_date"] = flows.due_date
    flows["quarter"] = flows.due_date.dt.to_period("Q")

    # planted cut-off: call due 31 Dec 2025, cash and booking on 2 Jan 2026
    cut_company = comps[(comps.fund_id == CUTOFF["fund_id"]) & (comps.slot == CUTOFF["slot"])].iloc[0]
    cut_mask = (flows.fund_id == CUTOFF["fund_id"]) & (flows.description == f"Investment in {cut_company['name']}")
    flows.loc[cut_mask, "value_date"] = pd.Timestamp(CUTOFF["value_date"])

    # ---- source 1: manager reports (capital account and schedule of investments), 8 quarters
    cap, soi = [], []
    gp_ids = {}
    for f in funds.itertuples():
        cs = comps[comps.fund_id == f.fund_id].sort_values("inv_date")
        for n, c in enumerate(cs.itertuples()):
            gp_ids[(f.fund_id, c.slot)] = f"{f.short}-{101 + n}"
        for q in QUARTERS:
            if (f.fund_id, str(q)) == (MISSING_REPORT["fund_id"], MISSING_REPORT["period"]):
                continue
            fq = flows[(flows.fund_id == f.fund_id) & (flows.quarter == q)]
            contributions = fq.loc[fq.flow_type == "Capital call", "amount_local"].sum()
            distributions = fq.loc[fq.flow_type == "Distribution", "amount_local"].sum()
            fees = fq.loc[fq.category == "Management fee", "amount_local"].sum()
            begin, end = lp_nav[(f.fund_id, q - 1)], lp_nav[(f.fund_id, q)]
            received = _qend(q) + pd.Timedelta(days=int(rng.integers(38, 61)))
            cap.append(dict(manager_id=f.manager_id, fund_id=f.fund_id, fund_name=f.fund_name, period_end=_qend(q),
                            statement_date=_qend(q), received_date=received, currency=f.currency,
                            nav_begin=begin, contributions=round(contributions, 2),
                            distributions=round(distributions, 2), management_fees=round(fees, 2),
                            net_gain_loss=round(end - begin - contributions + distributions + fees, 2), nav_end=end))
            for c in cs.itertuples():
                if c.inv_q > q:
                    continue
                gp_id, name = gp_ids[(f.fund_id, c.slot)], c.name
                if (f.fund_id, c.slot) == (RENAMED["fund_id"], RENAMED["slot"]) and q >= pd.Period(RENAMED["from_q"], "Q"):
                    gp_id, name = f"{f.short}-{131}", RENAMED["new_name"]
                held = _held(c, q)
                kpi = c.path[q] if held else {}
                soi.append(dict(manager_id=f.manager_id, fund_id=f.fund_id, period_end=_qend(q), gp_company_id=gp_id,
                                company_name=name, sector=c.sector, country=c.country,
                                investment_date=c.inv_date, status="Unrealised" if held else "Realised",
                                currency=f.currency, fund_ownership=c.stake, cost=c.cost,
                                realised_proceeds=0.0 if held else c.proceeds,
                                fair_value=_reported_fv(c, q) if held else 0.0,
                                revenue_ltm=round(kpi["revenue"], 0) if held else None,
                                ebitda_ltm=round(kpi["ebitda"], 0) if held else None,
                                net_debt=round(kpi["net_debt"], 0) if held else None))
    gp_cap = pd.DataFrame(cap)
    gp_soi = pd.DataFrame(soi)

    # ---- source 3: accounting ledger, since inception
    ledger = flows[flows.value_date <= _qend(REPORT_QUARTER)].copy()
    ledger["booked_date"] = [_add_bdays(d, int(rng.integers(0, 3))) for d in ledger.value_date]
    dup = ledger[(ledger.fund_id == DUPLICATE_CASH["fund_id"]) & (ledger.flow_type == "Distribution")
                 & (ledger.quarter == pd.Period(DUPLICATE_CASH["period"], "Q"))].iloc[[0]].copy()
    dup["booked_date"] = dup.booked_date + pd.Timedelta(days=6)
    dup["is_duplicate"] = True
    ledger["is_duplicate"] = False
    ledger = pd.concat([ledger, dup], ignore_index=True)
    ledger = ledger.merge(funds[["fund_id", "currency"]], on="fund_id")
    ledger["fx_rate"] = [round(fx_daily.at[d, c], 8) for d, c in zip(ledger.value_date, ledger.currency)]
    ledger["amount_usd"] = (ledger.amount_local * ledger.fx_rate).round(2)
    ledger = ledger.sort_values(["booked_date", "fund_id", "flow_type", "description"]).reset_index(drop=True)
    ledger["journal_id"] = [f"JE-{i:05d}" for i in range(10001, 10001 + len(ledger))]
    dup_ids = ledger.loc[ledger.is_duplicate, "journal_id"].tolist()
    orig_ids = ledger.loc[(ledger.description == dup.description.iloc[0]) & ~ledger.is_duplicate, "journal_id"].tolist()
    cut_journal = ledger.loc[(ledger.fund_id == CUTOFF["fund_id"])
                             & (ledger.description == f"Investment in {cut_company['name']}"), "journal_id"].iloc[0]
    acct = ledger[["journal_id", "fund_id", "flow_type", "category", "description", "value_date", "booked_date",
                   "currency", "amount_local", "fx_rate", "amount_usd"]]

    # ---- source 2: internal portfolio system
    comps = comps.sort_values(["inv_date", "fund_id"]).reset_index(drop=True)
    comps["company_id"] = [f"PC-{i:04d}" for i in range(1, len(comps) + 1)]
    master = pd.DataFrame(dict(
        company_id=comps.company_id, fund_id=comps.fund_id, company_name=comps.name, sector=comps.sector,
        country=comps.country, investment_date=comps.inv_date,
        created_date=comps.inv_date + pd.Timedelta(days=21),
        status=["Realised" if _exited(c) else "Active" for c in comps.itertuples()]))
    dup_c = comps[(comps.fund_id == DUPLICATE_RECORD["fund_id"]) & (comps.slot == DUPLICATE_RECORD["slot"])].iloc[0]
    dup_id = f"PC-{len(comps) + 1:04d}"
    dup_from = pd.Period(DUPLICATE_RECORD["from_q"], "Q")
    master = pd.concat([master, pd.DataFrame([dict(
        company_id=dup_id, fund_id=dup_c.fund_id, company_name=DUPLICATE_RECORD["name"], sector=dup_c.sector,
        country=dup_c.country, investment_date=dup_c.inv_date,
        created_date=_qend(dup_from) + pd.Timedelta(days=52), status="Active")])], ignore_index=True)
    xref = pd.DataFrame(dict(
        gp_company_id=[gp_ids[(c.fund_id, c.slot)] for c in comps.itertuples()],
        fund_id=comps.fund_id, company_id=comps.company_id))

    close = {q: {c: round(fx_daily.at[_close_bday(q), c], 8) for c in ("USD", "EUR", "GBP", "JPY")}
             for q in ALL_QUARTERS}
    nav_rows, hold_rows = [], []
    prev_hold = {}
    for f in funds.itertuples():
        cs = comps[comps.fund_id == f.fund_id]
        for q in QUARTERS:
            key = (f.fund_id, str(q))
            int_fx = 1.0 if f.currency == "USD" else round(close[q][f.currency] * (1 + rng.normal(0, 1.2e-4)), 8)
            gp_row = gp_cap[(gp_cap.fund_id == f.fund_id) & (gp_cap.period_end == _qend(q))]
            as_of, source, currency = _qend(q), "Manager statement", f.currency
            loaded = _qend(q) + pd.Timedelta(days=65)
            if key == (MISSING_REPORT["fund_id"], MISSING_REPORT["period"]):
                fq = flows[(flows.fund_id == f.fund_id) & (flows.value_date.dt.to_period("Q") == q)]
                nav_local = (lp_nav[(f.fund_id, q - 1)] + fq.loc[fq.flow_type == "Capital call", "amount_local"].sum()
                             - fq.loc[fq.flow_type == "Distribution", "amount_local"].sum())
                as_of, source = _qend(q - 1), "Roll-forward estimate"
                loaded = DATA_CUTOFF
            elif key == (ASOF_MISMATCH["fund_id"], ASOF_MISMATCH["period"]):
                g = gp_row.iloc[0]
                nav_local = g.nav_begin + g.contributions - g.distributions
                as_of = _qend(q - 1)
            else:
                nav_local = gp_row.iloc[0].nav_end
            if key == (CURRENCY_MISMATCH["fund_id"], CURRENCY_MISMATCH["period"]):
                currency, int_fx = "USD", 1.0
            nav_rows.append(dict(fund_id=f.fund_id, period_end=_qend(q), as_of_date=as_of, currency=currency,
                                 nav_local=round(nav_local, 2), fx_rate=int_fx,
                                 nav_usd=round(nav_local * int_fx, 2), source=source, loaded_at=loaded))
            if key == (MISSING_REPORT["fund_id"], MISSING_REPORT["period"]):
                continue
            for c in cs.itertuples():
                if not _held(c, q):
                    continue
                fv = _reported_fv(c, q)
                if key == (STALE_INTERNAL["fund_id"], STALE_INTERNAL["period"]) and c.company_id in prev_hold:
                    fv = prev_hold[c.company_id]
                ids = [c.company_id]
                if (c.fund_id, c.slot) == (DUPLICATE_RECORD["fund_id"], DUPLICATE_RECORD["slot"]) and q >= dup_from:
                    ids.append(dup_id)
                for cid in ids:
                    hold_rows.append(dict(fund_id=f.fund_id, period_end=_qend(q), company_id=cid, cost_local=c.cost,
                                          fair_value_local=fv, fx_rate=int_fx, fair_value_usd=round(fv * int_fx, 2)))
                prev_hold[c.company_id] = fv
    int_nav = pd.DataFrame(nav_rows)
    int_hold = pd.DataFrame(hold_rows)
    int_funds = funds[["fund_id", "manager_id", "manager", "fund_name", "currency", "vintage", "strategy", "region",
                       "commitment", "lp_ownership"]].copy()
    int_funds["first_close"] = [pd.Timestamp(f"{v}-01-01") for v in int_funds.vintage]
    int_funds["lp_ownership"] = int_funds.lp_ownership.round(6)

    renamed = comps[(comps.fund_id == RENAMED["fund_id"]) & (comps.slot == RENAMED["slot"])].iloc[0]
    stale_mgr = comps[(comps.fund_id == STALE_MANAGER["fund_id"]) & (comps.slot == STALE_MANAGER["slot"])].iloc[0]
    truth = dict(
        currency_mismatch=[dict(fund_id=CURRENCY_MISMATCH["fund_id"], period_end=str(_qend(pd.Period(CURRENCY_MISMATCH["period"], "Q")).date()))],
        asof_mismatch=[dict(fund_id=ASOF_MISMATCH["fund_id"], period_end=str(_qend(pd.Period(ASOF_MISMATCH["period"], "Q")).date()))],
        missing_report=[dict(fund_id=MISSING_REPORT["fund_id"], period_end=str(_qend(pd.Period(MISSING_REPORT["period"], "Q")).date()))],
        renamed_company=dict(fund_id=renamed.fund_id, company_id=renamed.company_id,
                             old_gp_id=gp_ids[(renamed.fund_id, renamed.slot)], new_gp_id=f"GPC-{131}",
                             periods=[str(_qend(q).date()) for q in QUARTERS if q >= pd.Period(RENAMED["from_q"], "Q")]),
        duplicate_company=dict(fund_id=dup_c.fund_id, company_id=dup_c.company_id, duplicate_id=dup_id,
                               periods=[str(_qend(q).date()) for q in QUARTERS if q >= dup_from]),
        stale_internal=dict(fund_id=STALE_INTERNAL["fund_id"],
                            period_end=str(_qend(pd.Period(STALE_INTERNAL["period"], "Q")).date())),
        stale_manager=dict(fund_id=stale_mgr.fund_id, company_id=stale_mgr.company_id,
                           gp_company_id=gp_ids[(stale_mgr.fund_id, stale_mgr.slot)], from_period=STALE_MANAGER["from_q"]),
        duplicate_cash=dict(fund_id=DUPLICATE_CASH["fund_id"], journal_ids=orig_ids + dup_ids),
        cutoff=dict(fund_id=CUTOFF["fund_id"], journal_id=cut_journal, due_date="2025-12-31",
                    value_date=CUTOFF["value_date"]),
    )
    tables = dict(gp_capital_accounts=gp_cap, gp_schedule_of_investments=gp_soi, int_funds=int_funds,
                  int_company_master=master, int_company_xref=xref, int_fund_nav=int_nav, int_holdings=int_hold,
                  acct_cash_flows=acct, fx_rates=fx)
    return tables, truth


def write(tables: dict, truth: dict, folder: Path = SOURCES) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        out = df.copy()
        for col in out.columns:
            if pd.api.types.is_datetime64_any_dtype(out[col]):
                out[col] = out[col].dt.strftime("%Y-%m-%d")
        out.to_csv(folder / f"{name}.csv", index=False)
    (folder.parent / "truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")


if __name__ == "__main__":
    t, tr = generate()
    write(t, tr)
    print({k: len(v) for k, v in t.items()})
