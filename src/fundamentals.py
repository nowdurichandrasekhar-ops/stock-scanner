"""Fundamental analysis of the eligible stocks from Screener exports the person downloaded:
  1. a screen export covering many stocks (e.g. Nifty 500) in data/screen/  -> ratios for every stock in one file
  2. optional per-company 'Export to Excel' workbooks in data/screener/      -> full statements and trends
Only stocks in eligible/eligible_stocks.csv are analysed. Company names are matched exactly, then by a reviewed alias
file, then by a unique abbreviation (reported for review). Nothing is invented: missing values stay blank."""
from __future__ import annotations
import argparse, collections, hashlib, json, re, sys, warnings
from datetime import date, datetime, timezone
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import screener_fundamentals as wbk  # noqa: E402
from name_match import match_names  # noqa: E402

SCREEN_SOURCE = "Screener.in screen export, downloaded by the user"
MIN_SCORE_COVERAGE = 60.0
# header text (second header row joined with '|' where present) -> (field, kind); 'pct' columns hold fractions
SCREEN_COLUMNS = {
    "Rs.|CMP": ("cmp", "num"), "P/E": ("pe", "num"), "Ind PE": ("industry_pe", "num"),
    "Qtr Profit Var": ("q_profit_var_pct", "pct"), "Qtr Sales Var": ("q_sales_var_pct", "pct"),
    "Sales growth": ("sales_growth_pct", "pct"), "Profit growth": ("profit_growth_pct", "pct"),
    "Profit Var 3Yrs": ("profit_var_3y_pct", "pct"), "PEG": ("peg", "num"), "RSI": ("rsi", "num"),
    "OPM": ("opm_pct", "pct"), "Debt / Eq": ("debt_to_equity", "num"), "ROE": ("roe_pct", "pct"),
    "CMP / Sales": ("cmp_to_sales", "num"), "ROCE": ("roce_pct", "pct"), "Int Coverage": ("interest_coverage", "num"),
    "Rs.|EPS 12M": ("eps_12m", "num"), "EV / EBITDA": ("ev_ebitda", "num"), "Sales Var 3Yrs": ("sales_var_3y_pct", "pct"),
    "Rs.Cr.|PAT 12M": ("pat_12m_cr", "num"), "EPS Var 3Yrs": ("eps_var_3y_pct", "pct"),
    "Exp Qtr Sales Var": ("exp_q_sales_var_pct", "pct"), "Beta": ("beta", "num"), "Volatility": ("volatility", "num"),
    "EBIDT Var 3Yrs": ("ebitda_var_3y_pct", "pct"), "Rs.Cr.|Div 5Yrs": ("dividend_5y_cr", "num"),
    "Rs.Cr.|NP Qtr": ("np_latest_qtr_cr", "num"), "Rs.Cr.|NP 2Qtr Bk": ("np_2q_back_cr", "num"),
    "Rs.Cr.|NP 3Qtr Bk": ("np_3q_back_cr", "num"), "Rs.Cr.|Exp Qtr NP": ("np_expected_qtr_cr", "num")}
FINANCIAL = re.compile(r"\b(bank|fin|finance|finserv|insur|insurance|life|amc|capital|housing|securities|exchange|bse|mcx|multi commodity)\b", re.I)
SCREEN_POINTS = {"sales_growth": 10, "profit_growth": 10, "quarter_momentum": 10, "roe": 15, "roce": 10,
                 "operating_margin": 10, "debt_equity": 10, "interest_cover": 5, "valuation_vs_industry": 10, "peg": 10}


# ------------------------------------------------------------------ reading the screen export
def to_number(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, str):
        v = v.replace(",", "").strip()
        if v in ("", "-", "NA", "N/A"):
            return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def file_date(path):
    m = re.search(r"(?<!\d)(\d{2})(\d{2})(\d{2})(?!\d)", Path(path).stem)
    if not m:
        return None
    try:
        return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def read_screen(path):
    """Return (DataFrame with one row per company and clean numeric fields, notes about the file)."""
    path = Path(path)
    notes = []
    if path.suffix.lower() == ".csv":
        raw = pd.read_csv(path, header=None, dtype=object).values.tolist()
    else:
        import openpyxl
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            raw = [list(r) for r in openpyxl.load_workbook(path, data_only=True).active.iter_rows(values_only=True)]
    if len(raw) < 3:
        raise wbk.WorkbookError("screen file has no data rows")
    h1, h2 = raw[0], raw[1]
    two_row = h2[0] in (None, "") and any(isinstance(x, str) and x for x in h2)
    body = raw[2:] if two_row else raw[1:]
    seen, cols = collections.Counter(), []
    for i, a in enumerate(h1):
        sub = h2[i] if two_row and i < len(h2) else None
        name = f"{a}|{sub}" if sub else str(a)
        seen[name] += 1
        cols.append(name if seen[name] == 1 else f"{name}#{seen[name]}")
    if "Company" not in cols:
        raise wbk.WorkbookError("no 'Company' column; is this a Screener screen export?")
    df = pd.DataFrame(body, columns=cols)
    df = df[df["Company"].notna() & (df["Company"].astype(str).str.strip() != "")].copy()
    out = pd.DataFrame({"company": df["Company"].astype(str).str.strip()})
    missing = []
    for header, (field, kind) in SCREEN_COLUMNS.items():
        if header not in df:
            missing.append(header)
            out[field] = None
            continue
        vals = df[header].map(to_number)
        out[field] = vals * 100 if kind == "pct" else vals
    out = out.reset_index(drop=True)
    if missing:
        notes.append(("screen_columns_missing", ", ".join(missing)))
    dup = out["company"].duplicated(keep=False)
    if dup.any():
        notes.append(("duplicate_company_names_in_screen", ", ".join(sorted(set(out.loc[dup, "company"]))[:5])))
    blank_block = out[[f for h, (f, k) in SCREEN_COLUMNS.items() if h.startswith(("Rs.|EPS", "EV /", "Beta"))]].isna().all(axis=1)
    if blank_block.any():
        first = int(blank_block.idxmax()) + 1
        notes.append(("screen_rows_without_second_column_group",
                      f"{int(blank_block.sum())} of {len(out)} companies have blank EPS/EV-EBITDA/Beta/quarter-profit columns "
                      f"(rows from #{first}); re-export those columns"))
    pct_cells = [v for h, (f, k) in SCREEN_COLUMNS.items() if k == "pct" for v in out[f].dropna().head(200)]
    if pct_cells and all(abs(v - round(v)) < 1e-6 for v in pct_cells):
        notes.append(("percentages_rounded_to_whole_numbers",
                      "growth, margin, ROE and ROCE columns are whole percentages; scores near a threshold are approximate"))
    return out, notes


def consistency_notes(m):
    notes = []
    pe, cmp_, eps = m.get("pe"), m.get("cmp"), m.get("eps_12m")
    if pe and cmp_ and eps and eps > 0 and abs(cmp_ / eps / pe - 1) > 0.15:
        notes.append(("pe_inconsistent_with_eps", f"P/E {pe:.1f} vs price/EPS {cmp_ / eps:.1f} (different profit definitions or a bad cell)"))
    return notes


def score_screen(m, financial=False):
    """financial=True drops margin, leverage, ROCE and interest-cover points: they are not comparable for banks/NBFCs."""
    first = lambda *xs: next((x for x in xs if x is not None), None)
    pe, ind = m.get("pe"), m.get("industry_pe")
    peg = m.get("peg")
    parts = {
        "sales_growth": wbk.band(m.get("sales_growth_pct"), [(15, 10), (8, 7), (1e-9, 3)]),
        "profit_growth": wbk.band(first(m.get("profit_var_3y_pct"), m.get("profit_growth_pct")), [(15, 10), (8, 7), (1e-9, 3)]),
        "quarter_momentum": wbk.band(m.get("q_profit_var_pct"), [(15, 10), (0, 6), (-15, 2)]),
        "roe": wbk.band(m.get("roe_pct"), [(20, 15), (12, 10), (1e-9, 5)]),
        "roce": wbk.band(m.get("roce_pct"), [(20, 10), (12, 7), (1e-9, 3)]),
        "operating_margin": wbk.band(m.get("opm_pct"), [(20, 10), (12, 7), (1e-9, 3)]),
        "debt_equity": wbk.band_low(m.get("debt_to_equity"), [(0.3, 10), (0.7, 7), (1.5, 3)]),
        "interest_cover": wbk.band(m.get("interest_coverage"), [(6, 5), (3, 3)]),
        "valuation_vs_industry": None if not pe or not ind or ind <= 0 else wbk.band_low(pe / ind, [(0.8, 10), (1.2, 7), (1.8, 3)]),
        "peg": None if peg is None else (0 if peg <= 0 else wbk.band_low(peg, [(1, 10), (2, 6), (3, 3)])),
    }
    if financial:
        for k in ("operating_margin", "debt_equity", "roce", "interest_cover"):
            parts[k] = None
    return finish(parts, SCREEN_POINTS)


def finish(parts, points):
    have = {k: v for k, v in parts.items() if v is not None}
    possible = sum(points[k] for k in have)
    coverage = round(possible / sum(points.values()) * 100, 1)
    score = round(sum(have.values()) / possible * 100, 1) if possible and coverage >= MIN_SCORE_COVERAGE else None
    return score, coverage


def classify(score):
    return ("Insufficient data" if score is None else "Strong" if score >= 75 else
            "Good" if score >= 60 else "Average" if score >= 40 else "Weak")


def screen_flags(m, name):
    chk = [(m.get("sales_growth_pct") is not None and m["sales_growth_pct"] < 0, "Sales declined (1y)"),
           (m.get("profit_growth_pct") is not None and m["profit_growth_pct"] < 0, "Profit declined (1y)"),
           (m.get("q_profit_var_pct") is not None and m["q_profit_var_pct"] < -15, "Latest quarter profit down >15% YoY"),
           (m.get("q_sales_var_pct") is not None and m["q_sales_var_pct"] < 0, "Latest quarter sales down YoY"),
           (m.get("debt_to_equity") is not None and m["debt_to_equity"] > 1, "Debt/equity above 1"),
           (m.get("interest_coverage") is not None and m["interest_coverage"] < 3, "Interest cover below 3"),
           (m.get("roe_pct") is not None and m["roe_pct"] < 10, "ROE below 10%"),
           (m.get("pe") and m.get("industry_pe") and m["pe"] > 1.5 * m["industry_pe"], "P/E above 1.5x industry P/E"),
           (m.get("pe") is None, "No P/E (loss-making or missing)")]
    flags = [t for c, t in chk if c]
    if FINANCIAL.search(name):
        flags.append("Possible financial company: margin, debt and ROCE are not comparable")
    return flags


# ------------------------------------------------------------------ orchestration
def pick_screen_file(folder, today):
    files = sorted(p for p in Path(folder).glob("*") if p.suffix.lower() in (".xlsx", ".csv"))
    if not files:
        return None, []
    dated = [(file_date(p), p) for p in files]
    best = max(dated, key=lambda x: (x[0] or date.min, x[1].name))
    notes = []
    if len(files) > 1:
        notes.append(("several_screen_files", f"using {best[1].name}; others ignored"))
    if best[0] is None:
        notes.append(("screen_file_date_unknown", f"no ddmmyy date in the name of {best[1].name}"))
    elif (today - best[0]).days > 10:
        notes.append(("stale_screen_file", f"{best[1].name} is dated {best[0]}"))
    return best[1], notes


def norm_symbol(sym):
    return re.sub(r"[^A-Z0-9]", "", str(sym).upper())


def link_symbols(eligible_symbols, tech_symbols):
    """Map each technical-file symbol to an eligible symbol: exact (case-insensitive) first, then the same
    symbol with punctuation removed (M&M vs M-M) if that is unambiguous. Symbols are never matched by prefix,
    so RELIANCE can never be confused with RECLTD. Returns {tech_symbol: (eligible_symbol or None, method)}."""
    elig = {str(x).strip().upper(): x for x in eligible_symbols}
    by_norm = collections.defaultdict(set)
    for x in eligible_symbols:
        by_norm[norm_symbol(x)].add(x)
    out = {}
    for t in tech_symbols:
        key = str(t).strip().upper()
        if key in elig:
            out[t] = (elig[key], "exact")
        elif len(by_norm.get(norm_symbol(t), ())) == 1:
            out[t] = (next(iter(by_norm[norm_symbol(t)])), "punctuation_normalised")
        else:
            out[t] = (None, "ambiguous" if by_norm.get(norm_symbol(t)) else "not_eligible")
    return out


def combine_with_technical(analysis, tech):
    links = link_symbols(list(analysis["symbol"]), list(tech["symbol"]))
    tech = tech.copy()
    tech["eligible_symbol"] = tech["symbol"].map(lambda x: links[x][0])
    tech = tech[tech["eligible_symbol"].notna()]
    fund = analysis.rename(columns={"symbol": "eligible_symbol"})
    return tech.merge(fund, on="eligible_symbol", how="left", suffixes=("", "_fund"))


def read_aliases(path):
    if not path or not Path(path).exists():
        return {}
    al = pd.read_csv(path, dtype=str).fillna("")
    return dict(zip(al["eligible_name"], al["source_name"]))


def run(eligible_csv, screen_dir, workbook_dir, technical_csv=None, aliases_csv=None, today=None):
    today = today or date.today()
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    eligible = pd.read_csv(eligible_csv, dtype=str).fillna("")
    for c in ("nse_symbol", "company_name", "name"):
        if c not in eligible:
            raise SystemExit(f"STOPPED: eligible file lacks column {c}")
    eligible = eligible[eligible.nse_symbol.str.strip() != ""].drop_duplicates("nse_symbol")
    targets = {r.nse_symbol: [r.name, r.company_name] for r in eligible.itertuples()}
    aliases = read_aliases(aliases_csv)
    issues = []
    add = lambda sym, kind, detail="": issues.append({"symbol": sym, "issue": kind, "detail": detail})
    close = {}
    if technical_csv and Path(technical_csv).exists():
        t = pd.read_csv(technical_csv)
        links = link_symbols(list(targets), list(t["symbol"]))
        for ts, (es, how) in links.items():
            if es is None:
                add(ts, "technical_symbol_not_in_eligible_list", "ignored; never added as a candidate" if how == "not_eligible" else how)
            else:
                close[es] = float(t.loc[t["symbol"] == ts, "close"].iloc[0])
                if how != "exact":
                    add(es, "technical_symbol_matched_by_" + how, f"{ts} -> {es} (please confirm)")
        for es in targets:
            if es not in close:
                add(es, "no_technical_row_for_eligible_stock", "run the technical pipeline or check the symbol")
    # ---- screen export
    screen, screen_match, screen_name = None, {}, ""
    sfile, notes = pick_screen_file(screen_dir, today) if Path(screen_dir).exists() else (None, [])
    for k, d in notes:
        add("", k, d)
    if sfile is not None:
        try:
            screen, snotes = read_screen(sfile)
            screen_name = sfile.name
            for k, d in snotes:
                add("", k, d)
            screen_match = match_names(targets, dict(enumerate(screen["company"])), aliases)
        except Exception as e:
            add("", "unreadable_screen_file", f"{sfile.name}: {e}")
            screen = None
    # ---- per-company workbooks
    books = {}
    for f in sorted(Path(workbook_dir).glob("*.xlsx")) if Path(workbook_dir).exists() else []:
        try:
            books[f.name] = wbk.read_workbook(f)
        except Exception as e:
            add("", "unreadable_workbook", f"{f.name}: {e}")
    wb_match = match_names(targets, {n: b["company"] for n, b in books.items()}, aliases) if books else {}
    used = {m["id"] for m in wb_match.values() if m["id"]}
    ignored = [b["company"] for n, b in books.items() if n not in used]
    if ignored:
        add("", "workbooks_not_matched_to_eligible_stocks", f"{len(ignored)} ignored, e.g. {', '.join(sorted(ignored)[:5])}")
    if screen is None and not books:
        raise SystemExit("STOPPED: no screen export and no company workbooks found")
    rows, annual_out, quarter_out = [], [], []
    for r in eligible.itertuples():
        sym, comp = r.nse_symbol.strip(), r.company_name or r.name
        row = {"symbol": sym, "company_name": comp, "eligible_list_name": r.name, "retrieved_at_utc": stamp}
        flags, scores = [], {}
        # screen part
        sm = screen_match.get(sym)
        if screen is not None:
            if sm and sm["id"] is not None:
                m = {k: (None if pd.isna(v) else v) for k, v in screen.iloc[sm["id"]].to_dict().items()}
                row.update(screen_file=screen_name, screen_company=m.pop("company"), screen_match_method=sm["method"])
                row.update({f"scr_{k}": v for k, v in m.items()})
                financial = bool(FINANCIAL.search(f"{r.name} {comp}"))
                sc, cov = score_screen(m, financial)
                row.update(scr_score=sc, scr_score_coverage_pct=cov)
                scores["screen"] = sc
                flags += screen_flags(m, f"{r.name} {comp}")
                if sm["method"] != "exact_name":
                    add(sym, "name_matched_by_" + sm["method"], f"'{r.name}' -> '{row['screen_company']}' (please confirm)")
                for k, d in consistency_notes(m):
                    add(sym, k, d)
                if m.get("pe") is not None and m.get("eps_12m") is None:
                    add(sym, "screen_columns_blank_for_stock", "EPS, EV/EBITDA, Beta and quarterly profit columns are blank in the screen file")
                if close.get(sym) and m.get("cmp") and abs(m["cmp"] / close[sym] - 1) > 0.05:
                    add(sym, "price_differs_from_market_close", f"screen {m['cmp']} vs pipeline close {close[sym]}")
            else:
                why = sm["method"] if sm else "unmatched"
                cand = ", ".join(screen.iloc[i]["company"] for i in (sm or {}).get("candidates", [])[:3])
                add(sym, "not_found_in_screen_file", f"{why}{'; possible: ' + cand if cand else ''} (add to name_aliases.csv if it is the same company)")
        # workbook part
        wm = wb_match.get(sym)
        if wm and wm["id"] is not None:
            wrow, wiss, a, q = wbk.analyse(books[wm["id"]], today, close.get(sym))
            row.update(workbook_file=wm["id"], workbook_match_method=wm["method"])
            ren = {"fundamental_score": "wb_score", "score_coverage_pct": "wb_score_coverage_pct"}
            row.update({ren.get(k, f"wb_{k}"): v for k, v in wrow.items() if k not in ("red_flags", "classification")})
            scores["workbook"] = wrow["fundamental_score"]
            flags += [x for x in wrow["red_flags"].split("; ") if x]
            for k, d in wiss:
                add(sym, k, d)
            if wm["method"] != "exact_name":
                add(sym, "name_matched_by_" + wm["method"], f"'{r.name}' -> '{books[wm['id']]['company']}' (please confirm)")
            annual_out.append(a.reset_index().assign(symbol=sym, company_name=comp))
            quarter_out.append(q.reset_index().assign(symbol=sym, company_name=comp))
        elif books and wm and wm["method"] not in ("unmatched",):
            add(sym, "workbook_" + wm["method"], ", ".join(map(str, wm["candidates"][:3])))
        # combined result
        if scores.get("workbook") is not None:
            final, basis = scores["workbook"], "company workbook"
        elif scores.get("screen") is not None:
            final, basis = scores["screen"], "screen export"
        else:
            final, basis = None, ""
        have = [n for n, ok in (("screen", "screen_file" in row), ("workbook", "workbook_file" in row)) if ok]
        cov = row.get("wb_score_coverage_pct") if basis == "company workbook" else row.get("scr_score_coverage_pct")
        label = classify(final) + (" (limited data)" if final is not None and cov is not None and cov < 80 else "")
        row.update(fundamental_score=final, score_basis=basis, classification=label,
                   data_sources=" + ".join(have) or "none", red_flags="; ".join(dict.fromkeys(flags)))
        if not have:
            add(sym, "no_fundamental_data", "stock not found in any supplied file")
        rows.append(row)
    analysis = pd.DataFrame(rows)
    lead = ["symbol", "company_name", "classification", "fundamental_score", "score_basis", "data_sources", "red_flags",
            "eligible_list_name", "screen_company", "screen_match_method", "workbook_file", "workbook_match_method"]
    analysis = analysis.reindex(columns=lead + [c for c in analysis.columns if c not in lead])
    scored = int(analysis["fundamental_score"].notna().sum())
    bad_kinds = {"unreadable_workbook", "unreadable_screen_file", "no_fundamental_data", "not_found_in_screen_file"}
    summary = {"run_at_utc": stamp, "status": "ok" if scored == len(eligible) and not any(i["issue"] in bad_kinds for i in issues) else "partial",
               "eligible_symbols": len(eligible), "symbols_with_score": scored,
               "symbols_found_in_screen": sum(1 for v in screen_match.values() if v["id"] is not None),
               "workbooks_matched": len(used), "screen_file": screen_name,
               "name_matches_to_confirm": [f"{i['symbol']}: {i['detail']}" for i in issues if i["issue"].startswith("name_matched_by_")],
               "not_in_any_file": [s for s in eligible.nse_symbol if analysis.set_index("symbol").at[s, "data_sources"] == "none"],
               "issue_count": len(issues), "sources": [SCREEN_SOURCE, wbk.SOURCE],
               "disclaimer": "Figures come from Screener exports; verify against company filings. Not investment advice."}
    return analysis, issues, summary, annual_out, quarter_out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eligible", default="eligible/eligible_stocks.csv")
    ap.add_argument("--screen-dir", default="data/screen")
    ap.add_argument("--workbook-dir", default="data/screener")
    ap.add_argument("--aliases", default="data/name_aliases.csv")
    ap.add_argument("--technical", default="")
    ap.add_argument("--annual-dir", default="data/fundamentals")
    ap.add_argument("--output-dir", default="output")
    a = ap.parse_args()
    analysis, issues, summary, ann, qtr = run(a.eligible, a.screen_dir, a.workbook_dir, a.technical, a.aliases)
    files = {(a.output_dir, "fundamental_analysis.csv"): analysis,
             (a.output_dir, "fundamental_issues.csv"): pd.DataFrame(issues, columns=["symbol", "issue", "detail"]),
             (a.output_dir, "fundamental_summary.json"): json.dumps(summary, indent=2) + "\n"}
    if ann:
        files[(a.annual_dir, "annual_financials.csv")] = pd.concat(ann, ignore_index=True)
        files[(a.annual_dir, "quarterly_results.csv")] = pd.concat(qtr, ignore_index=True)
    if a.technical and Path(a.technical).exists():
        files[(a.output_dir, "fundamental_technical_combined.csv")] = combine_with_technical(analysis, pd.read_csv(a.technical))
    wbk.publish(files)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
