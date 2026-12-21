"""Per-company analysis from Screener 'Export to Excel' workbooks (see fundamentals.py for the
entry point, matching and outputs). Every figure is read from the 'Data Sheet' or derived by a documented
formula; nothing is estimated, and missing values stay blank. Amounts are Rs crore."""
from __future__ import annotations
import argparse, json, math, os, sys, warnings
from datetime import date, datetime, timezone
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

SOURCE = "Screener.in 'Export to Excel' (Data Sheet), downloaded by the user"
MIN_SCORE_COVERAGE = 60.0

PL = {"sales": "sales", "raw material cost": "raw_material", "change in inventory": "chg_inventory",
      "power and fuel": "power_fuel", "other mfr. exp": "other_mfr", "employee cost": "employee_cost",
      "selling and admin": "selling_admin", "other expenses": "other_expenses",
      "other income": "other_income", "depreciation": "depreciation", "interest": "interest",
      "profit before tax": "pbt", "tax": "tax", "net profit": "net_profit", "dividend amount": "dividend"}
QTR = {"sales": "sales", "expenses": "expenses", "other income": "other_income", "depreciation": "depreciation",
       "interest": "interest", "profit before tax": "pbt", "tax": "tax", "net profit": "net_profit",
       "operating profit": "operating_profit_reported"}
BS = {"equity share capital": "equity_capital", "reserves": "reserves", "borrowings": "borrowings",
      "other liabilities": "other_liabilities", "net block": "net_block", "capital work in progress": "cwip",
      "investments": "investments", "other assets": "other_assets", "receivables": "receivables",
      "inventory": "inventory", "cash & bank": "cash", "no. of equity shares": "shares"}
CF = {"cash from operating activity": "cfo", "cash from investing activity": "cfi",
      "cash from financing activity": "cff", "net cash flow": "net_cash_flow"}
MARKERS = {"profit & loss": "pl", "quarters": "q", "balance sheet": "bs", "cash flow:": "cf",
           "price:": "price", "derived:": "derived", "meta": "meta"}
MAPS = {"pl": PL, "q": QTR, "bs": BS, "cf": CF}

ANALYSIS_POINTS = {"sales_growth": 10, "profit_growth": 10, "quarter_momentum": 10, "roe": 15, "roce": 10,
                   "operating_margin": 10, "margin_trend": 5, "debt_equity": 10, "cash_conversion": 10,
                   "valuation_pe": 10}


class WorkbookError(Exception):
    pass


def num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def clean_div(a, b):
    r = a / b.where(b != 0)
    return r.where(r.abs() != float("inf"))


# ---------------------------------------------------------------- reading the workbook
def read_workbook(path):
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    if "Data Sheet" not in wb.sheetnames:
        raise WorkbookError("no 'Data Sheet' tab (is this a Screener export?)")
    ws = wb["Data Sheet"]
    meta, series, dates = {}, {k: {} for k in ("pl", "q", "bs", "cf")}, {}
    price, section, totals = {}, None, 0
    company = None
    for row in ws.iter_rows(values_only=True):
        label = row[0].strip() if isinstance(row[0], str) else None
        if not label:
            continue
        low = label.lower()
        if low == "company name":
            company = row[1]
        elif low in MARKERS:
            section = MARKERS[low]
            totals = 0
            if section == "price":
                price = {i: num(v) for i, v in enumerate(row) if i and num(v) is not None}
        elif section == "meta":
            meta[low] = num(row[1])
        elif low == "report date" and section in MAPS:
            dates[section] = {i: v.date() for i, v in enumerate(row) if i and isinstance(v, datetime)}
        elif section in MAPS and section in dates:
            field = None
            if low == "total" and section == "bs":
                field = ("total_liabilities", "total_assets")[min(totals, 1)]
                totals += 1
            else:
                field = MAPS[section].get(low)
            if field:
                for i, d in dates[section].items():
                    v = num(row[i]) if i < len(row) else None
                    if v is not None:
                        series[section].setdefault(field, {})[d] = v
    if not company or "pl" not in dates:
        raise WorkbookError("company name or annual Report Date row not found")
    annual_dates = sorted(set(dates["pl"].values()) | set(dates.get("bs", {}).values()) | set(dates.get("cf", {}).values()))
    annual = pd.DataFrame(index=pd.Index(annual_dates, name="period_end"))
    for sec in ("pl", "bs", "cf"):
        for field, vals in series[sec].items():
            annual[field] = pd.Series(vals)
    annual["price"] = pd.Series({dates["pl"][i]: v for i, v in price.items() if i in dates["pl"]})
    q = pd.DataFrame(index=pd.Index(sorted(dates.get("q", {}).values()), name="period_end"))
    for field, vals in series["q"].items():
        q[field] = pd.Series(vals)
    return {"company": str(company).strip(), "meta": meta, "annual": annual.sort_index().astype(float),
            "quarterly": q.sort_index().astype(float)}


# ---------------------------------------------------------------- derived figures
def col(df, name):
    return df[name] if name in df else pd.Series(float("nan"), index=df.index)


def annual_derived(a):
    a = a.copy()
    s = lambda n: col(a, n)
    a["operating_profit"] = s("pbt") + s("interest") + s("depreciation") - s("other_income")
    a["expenses"] = s("sales") - a["operating_profit"]
    a["opm_pct"] = clean_div(a["operating_profit"], s("sales")) * 100
    a["net_margin_pct"] = clean_div(s("net_profit"), s("sales")) * 100
    shares_cr = s("shares") / 1e7
    a["eps"] = clean_div(s("net_profit"), shares_cr)
    a["equity"] = s("equity_capital") + s("reserves")
    a["book_value_per_share"] = clean_div(a["equity"], shares_cr)
    a["roe_pct"] = clean_div(s("net_profit"), a["equity"].rolling(2).mean()) * 100
    a["roce_pct"] = clean_div(s("pbt") + s("interest"), a["equity"] + s("borrowings")) * 100
    a["debt_to_equity"] = clean_div(s("borrowings"), a["equity"].where(a["equity"] > 0))
    a["interest_coverage"] = clean_div(s("pbt") + s("interest"), s("interest").where(s("interest") > 0))
    a["receivable_days"] = clean_div(s("receivables"), s("sales")) * 365
    a["inventory_days"] = clean_div(s("inventory"), s("sales")) * 365
    a["cfo_to_pat"] = clean_div(s("cfo"), s("net_profit").where(s("net_profit") > 0))
    a["dividend_payout_pct"] = clean_div(s("dividend"), s("net_profit").where(s("net_profit") > 0)) * 100
    return a


def quarterly_derived(q):
    q = q.copy()
    ident = col(q, "pbt") + col(q, "interest") + col(q, "depreciation") - col(q, "other_income")
    q["operating_profit"] = col(q, "operating_profit_reported").fillna(ident)
    q["opm_pct"] = clean_div(q["operating_profit"], col(q, "sales")) * 100
    return q


def growth(current, previous):
    """% change; None when there is no meaningful base (missing, zero or negative)."""
    if current is None or previous is None or pd.isna(current) or pd.isna(previous) or previous <= 0:
        return None
    return (current - previous) / previous * 100


def cagr(series, years):
    s = series.dropna()
    if len(s) <= years:
        return None
    start, end = s.iloc[-years - 1], s.iloc[-1]
    # the points must really be `years` annual periods apart
    gap = (s.index[-1] - s.index[-years - 1]).days
    if start <= 0 or end <= 0 or abs(gap - 365.25 * years) > 20 * years:
        return None
    return ((end / start) ** (1 / years) - 1) * 100


def year_ago(df, field, latest_date):
    for d in df.index[::-1]:
        if 350 <= (latest_date - d).days <= 380 and not pd.isna(df.at[d, field]):
            return df.at[d, field]
    return None


def ttm(q, field):
    last4 = q[field].dropna().tail(4) if field in q else pd.Series(dtype=float)
    if len(last4) < 4 or not 260 <= (last4.index[-1] - last4.index[0]).days <= 290:
        return None
    return float(last4.sum())


def band(v, steps, floor=0):
    return None if v is None else next((p for thr, p in steps if v >= thr), floor)


def band_low(v, steps, floor=0):
    return None if v is None else next((p for thr, p in steps if v < thr), floor)


def val(df, field, i=-1):
    try:
        v = df[field].iloc[i]
    except (KeyError, IndexError):
        return None
    return None if pd.isna(v) else float(v)


def analyse(wb, today, technical_close=None):
    a, q = annual_derived(wb["annual"]), quarterly_derived(wb["quarterly"])
    meta, issues = wb["meta"], []
    price, mcap = meta.get("current price"), meta.get("market capitalization")
    la = a.index[-1]
    lq = q.index[-1] if len(q) else None
    shares_cr = (val(a, "shares") or 0) / 1e7 or (mcap / price if mcap and price else None)
    row = {"latest_annual_period": la.isoformat(), "latest_quarter_end": lq.isoformat() if lq else None,
           "annual_periods": int(a["sales"].notna().sum()), "quarterly_periods": len(q),
           "current_price": price, "market_cap_cr": mcap}
    for f in ("sales", "expenses", "operating_profit", "opm_pct", "net_profit", "net_margin_pct", "eps",
              "roe_pct", "roce_pct", "debt_to_equity", "interest_coverage", "book_value_per_share",
              "receivable_days", "inventory_days", "cfo", "cfi", "cff", "cfo_to_pat", "borrowings", "cash"):
        row[f if f not in ("sales", "net_profit", "expenses", "operating_profit", "cfo", "cfi", "cff",
                           "borrowings", "cash") else f"{f}_cr"] = val(a, f)
    prev = a.iloc[-2] if len(a) > 1 else None
    row["sales_growth_yoy_pct"] = growth(val(a, "sales"), None if prev is None else prev.get("sales"))
    row["profit_growth_yoy_pct"] = growth(val(a, "net_profit"), None if prev is None else prev.get("net_profit"))
    row["eps_growth_yoy_pct"] = growth(val(a, "eps"), None if prev is None else prev.get("eps"))
    for n in (3, 5, 9):
        row[f"sales_cagr_{n}y_pct"] = cagr(col(a, "sales"), n)
        row[f"profit_cagr_{n}y_pct"] = cagr(col(a, "net_profit"), n)
    opm = col(a, "opm_pct").dropna()
    row["opm_3y_ago_pct"] = float(opm.iloc[-4]) if len(opm) >= 4 else None
    row["opm_change_3y_pp"] = None if row["opm_3y_ago_pct"] is None else float(opm.iloc[-1]) - row["opm_3y_ago_pct"]
    row["opm_last5_pct"] = "; ".join(f"{x:.1f}" for x in opm.tail(5)) or None
    row["avg_roe_5y_pct"] = float(col(a, "roe_pct").dropna().tail(5).mean()) if col(a, "roe_pct").notna().sum() >= 3 else None
    # quarterly
    if lq is not None:
        row.update(latest_quarter_sales_cr=val(q, "sales"), latest_quarter_net_profit_cr=val(q, "net_profit"),
                   latest_quarter_opm_pct=val(q, "opm_pct"))
        ya_s, ya_p, ya_o = (year_ago(q, f, lq) for f in ("sales", "net_profit", "opm_pct"))
        row["q_sales_yoy_pct"] = growth(val(q, "sales"), ya_s)
        row["q_net_profit_yoy_pct"] = growth(val(q, "net_profit"), ya_p)
        row["q_opm_change_yoy_pp"] = None if ya_o is None or val(q, "opm_pct") is None else val(q, "opm_pct") - ya_o
        row["q_sales_qoq_pct"] = growth(val(q, "sales"), val(q, "sales", -2))
        row["q_net_profit_qoq_pct"] = growth(val(q, "net_profit"), val(q, "net_profit", -2))
    ttm_np, ttm_sales, ttm_op = ttm(q, "net_profit"), ttm(q, "sales"), ttm(q, "operating_profit")
    row.update(ttm_sales_cr=ttm_sales, ttm_net_profit_cr=ttm_np, ttm_operating_profit_cr=ttm_op,
               ttm_opm_pct=None if not ttm_sales or ttm_op is None else ttm_op / ttm_sales * 100)
    ttm_eps = ttm_np / shares_cr if ttm_np is not None and shares_cr else None
    bvps = val(a, "book_value_per_share")
    row["ttm_eps"] = ttm_eps
    row["pe_ttm"] = price / ttm_eps if price and ttm_eps and ttm_eps > 0 else None
    eps_fy = val(a, "eps")
    row["pe_latest_fy"] = price / eps_fy if price and eps_fy and eps_fy > 0 else None
    row["price_to_book"] = price / bvps if price and bvps and bvps > 0 else None
    row["dividend_yield_pct"] = (val(a, "dividend") / mcap * 100) if mcap and val(a, "dividend") is not None else None
    row["dividend_payout_pct"] = val(a, "dividend_payout_pct")
    graham = (22.5 * ttm_eps * bvps) ** 0.5 if ttm_eps and bvps and ttm_eps > 0 and bvps > 0 else None
    row["graham_number_estimate"] = graham
    row["price_vs_graham_pct"] = (price / graham - 1) * 100 if price and graham else None
    row["industry_pe"] = None  # not part of the Screener export
    cum = a.tail(3)
    cum_pat, cum_cfo = col(cum, "net_profit").sum(min_count=3), col(cum, "cfo").sum(min_count=3)
    row["cfo_to_pat_3y"] = float(cum_cfo / cum_pat) if pd.notna(cum_pat) and pd.notna(cum_cfo) and cum_pat > 0 else None
    # ---- data-quality checks
    tl, ta = val(a, "total_liabilities"), val(a, "total_assets")
    if tl is not None and ta is not None and abs(tl - ta) > 0.005 * max(abs(tl), abs(ta)):
        issues.append(("balance_sheet_mismatch", f"liabilities {tl} vs assets {ta}"))
    rep = col(q, "operating_profit_reported")
    bad = [d.isoformat() for d in q.index if pd.notna(rep[d]) and pd.notna(q.at[d, "pbt"]) and
           abs((q.at[d, "pbt"] + q.at[d, "interest"] + q.at[d, "depreciation"] - q.at[d, "other_income"]) - rep[d])
           > max(1.0, 0.01 * abs(rep[d]))]
    if bad:
        issues.append(("operating_profit_identity_mismatch", ", ".join(bad[:4])))
    cf3 = [val(a, k) for k in ("cfo", "cfi", "cff", "net_cash_flow")]
    if None not in cf3 and abs(sum(cf3[:3]) - cf3[3]) > max(1.0, 0.01 * abs(cf3[0])):
        issues.append(("cash_flow_does_not_add_up", f"{sum(cf3[:3]):.1f} vs {cf3[3]:.1f}"))
    if lq is None:
        issues.append(("no_quarterly_data", ""))
    elif (today - lq).days > 200:
        issues.append(("stale_quarterly_results", f"latest quarter {lq}"))
    if (today - la).days > 450:
        issues.append(("stale_annual_results", f"latest year {la}"))
    if technical_close and price and abs(price / technical_close - 1) > 0.05:
        issues.append(("price_differs_from_market_close", f"export {price} vs pipeline close {technical_close}"))
    if row["annual_periods"] < 5:
        issues.append(("short_annual_history", f"{row['annual_periods']} years"))
    # ---- score
    parts = {
        "sales_growth": band(row["sales_cagr_5y_pct"] if row["sales_cagr_5y_pct"] is not None else row["sales_cagr_3y_pct"],
                             [(15, 10), (8, 7), (1e-9, 3)]),
        "profit_growth": band(row["profit_cagr_5y_pct"] if row["profit_cagr_5y_pct"] is not None else row["profit_cagr_3y_pct"],
                              [(15, 10), (8, 7), (1e-9, 3)]),
        "quarter_momentum": band(row.get("q_net_profit_yoy_pct"), [(15, 10), (0, 6), (-15, 2)]),
        "roe": band(row["roe_pct"], [(20, 15), (12, 10), (1e-9, 5)]),
        "roce": band(row["roce_pct"], [(20, 10), (12, 7), (1e-9, 3)]),
        "operating_margin": band(row["opm_pct"], [(20, 10), (12, 7), (1e-9, 3)]),
        "margin_trend": band(row["opm_change_3y_pp"], [(2, 5), (-2, 3)]),
        "debt_equity": band_low(row["debt_to_equity"], [(0.3, 10), (0.7, 7), (1.5, 3)]),
        "cash_conversion": band(row["cfo_to_pat_3y"], [(0.8, 10), (0.5, 5)]),
        "valuation_pe": None if row["pe_ttm"] is None else band_low(row["pe_ttm"], [(20, 10), (30, 7), (45, 3)]),
    }
    have = {k: v for k, v in parts.items() if v is not None}
    possible = sum(ANALYSIS_POINTS[k] for k in have)
    coverage = round(possible / sum(ANALYSIS_POINTS.values()) * 100, 1)
    score = round(sum(have.values()) / possible * 100, 1) if possible and coverage >= MIN_SCORE_COVERAGE else None
    flags = [t for c, t in [
        (row["sales_growth_yoy_pct"] is not None and row["sales_growth_yoy_pct"] < 0, "Annual sales declined"),
        (row["profit_growth_yoy_pct"] is not None and row["profit_growth_yoy_pct"] < 0, "Annual net profit declined"),
        (row.get("q_net_profit_yoy_pct") is not None and row["q_net_profit_yoy_pct"] < -15, "Latest quarter profit down >15% YoY"),
        (row.get("q_sales_yoy_pct") is not None and row["q_sales_yoy_pct"] < 0, "Latest quarter sales down YoY"),
        (row["debt_to_equity"] is not None and row["debt_to_equity"] > 1, "Debt/equity above 1"),
        (row["interest_coverage"] is not None and row["interest_coverage"] < 3, "Interest cover below 3"),
        (row["cfo_to_pat_3y"] is not None and row["cfo_to_pat_3y"] < 0.5, "Operating cash flow below half of profit (3y)"),
        (row["opm_change_3y_pp"] is not None and row["opm_change_3y_pp"] < -2, "Operating margin down >2 points in 3 years")] if c]
    row.update(fundamental_score=score, score_coverage_pct=coverage, red_flags="; ".join(flags),
               classification=("Insufficient data" if score is None else "Strong" if score >= 75 else
                               "Good" if score >= 60 else "Average" if score >= 40 else "Weak"))
    if score is None:
        issues.append(("score_withheld", f"coverage {coverage}% < {MIN_SCORE_COVERAGE}%"))
    return row, issues, a, q


# ---------------------------------------------------------------- publishing
def publish(files):
    staged = []
    for (folder, name), content in files.items():
        Path(folder).mkdir(parents=True, exist_ok=True)
        tmp = Path(folder) / f".{name}.tmp"
        content.to_csv(tmp, index=False) if isinstance(content, pd.DataFrame) else tmp.write_text(content)
        staged.append((tmp, Path(folder) / name))
    for tmp, final in staged:
        os.replace(tmp, final)
