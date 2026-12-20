"""Independent fundamentals stage for stock-scanner. Uses best-effort Yahoo Finance data."""
from __future__ import annotations
import argparse, json, logging, math, time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import yfinance as yf

LOG = logging.getLogger("fundamentals")
ANNUAL_ALIASES = {
    "revenue": ["Total Revenue", "Operating Revenue", "TotalRevenue"],
    "operating_income": ["Operating Income", "OperatingIncome"],
    "ebitda": ["EBITDA", "Normalized EBITDA"],
    "net_income": ["Net Income", "NetIncome"],
    "basic_eps": ["Basic EPS", "BasicEPS"],
    "total_assets": ["Total Assets", "TotalAssets"],
    "current_liabilities": ["Current Liabilities", "CurrentLiabilities"],
    "total_debt": ["Total Debt", "Long Term Debt", "LongTermDebt"],
    "cash": ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments",
             "CashAndCashEquivalents"],
    "operating_cash_flow": ["Operating Cash Flow", "OperatingCashFlow"],
    "capital_expenditure": ["Capital Expenditure", "CapitalExpenditure"],
}
QUARTERLY_ALIASES = {k:v for k,v in ANNUAL_ALIASES.items() if k in
                     ("revenue","operating_income","net_income","basic_eps")}

def num(x):
    try:
        if x is None or pd.isna(x): return None
        x=float(x)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError): return None

def first_value(frame, aliases, col):
    if frame is None or frame.empty: return None
    for key in aliases:
        if key in frame.index:
            return num(frame.loc[key, col])
    return None

def statement_rows(symbol, company, frame, aliases, period_type, fetched_at):
    rows=[]
    if frame is None or frame.empty: return rows
    for col in frame.columns:
        period=pd.Timestamp(col).date().isoformat()
        row={"symbol":symbol,"company_name":company,"period_end":period,
             "period_type":period_type,"provider":"Yahoo Finance via yfinance",
             "retrieved_at_utc":fetched_at}
        for field, names in aliases.items(): row[field]=first_value(frame,names,col)
        rows.append(row)
    return rows

def growth(current, previous):
    if current is None or previous in (None, 0): return None
    return (current/abs(previous)-1)*100 if previous > 0 else None

def score_stock(annual, quarterly, info):
    # Transparent 100-point score; unavailable components are excluded and score is rescaled.
    latest = annual[0] if annual else {}
    prior = annual[1] if len(annual)>1 else {}
    rev_g=growth(latest.get("revenue"),prior.get("revenue"))
    profit_g=growth(latest.get("net_income"),prior.get("net_income"))
    revenue=latest.get("revenue"); op=latest.get("operating_income")
    ni=latest.get("net_income"); assets=latest.get("total_assets")
    debt=latest.get("total_debt"); cash=latest.get("cash")
    ocf=latest.get("operating_cash_flow"); capex=latest.get("capital_expenditure")
    opm=(op/revenue*100) if op is not None and revenue else None
    netm=(ni/revenue*100) if ni is not None and revenue else None
    fcf=(ocf-abs(capex)) if ocf is not None and capex is not None else None
    debt_equity=(debt/info.get("totalStockholderEquity")) if debt is not None and info.get("totalStockholderEquity") else None
    roe=num(info.get("returnOnEquity"))
    pe=num(info.get("trailingPE"))
    components=[]
    def add(name, value, points, max_points):
        if value is not None:
            components.append((name, max(0,min(max_points,points)),max_points))
if rev_g is not None:
        add("sales_growth",rev_g, 15 if rev_g>=15 else 10 if rev_g>=8 else 5 if rev_g>0 else 0,15)
    if profit_g is not None:
        add("profit_growth",profit_g, 15 if profit_g>=15 else 10 if profit_g>=8 else 5 if profit_g>0 else 0,15)
    if roe is not None:
        add("roe",roe*100, 15 if roe>=.20 else 10 if roe>=.12 else 5 if roe>0 else 0,15)
    if opm is not None:
        add("operating_margin",opm, 15 if opm>=20 else 10 if opm>=12 else 5 if opm>0 else 0,15)
    if debt_equity is not None: add("debt_equity",debt_equity,10 if debt_equity<.3 else 7 if debt_equity<.7 else 3 if debt_equity<1.5 else 0,10)
    if fcf is not None: add("cash_flow",fcf,10 if fcf>0 else 0,10)
    if pe is not None: add("valuation_pe",pe,10 if 0<pe<20 else 7 if pe<30 and pe>0 else 3 if pe<45 and pe>0 else 0,10)
    if cash is not None and debt is not None:
        add("net_cash",cash-debt,10 if cash>=debt else 4 if cash>0 else 0,10)
    possible=sum(x[2] for x in components)
    score=round(sum(x[1] for x in components)/possible*100,1) if possible else None
    flags=[]
    if rev_g is not None and rev_g<0: flags.append("Annual revenue declined")
    if profit_g is not None and profit_g<0: flags.append("Annual net profit declined")
    if fcf is not None and fcf<0: flags.append("Negative free cash flow")
    if debt_equity is not None and debt_equity>1: flags.append("Debt/equity above 1")
    if quarterly and len(quarterly)>=2:
        q0,q1=quarterly[0],quarterly[1]
        qg=growth(q0.get("revenue"),q1.get("revenue"))
        if qg is not None and qg<0: flags.append("Latest quarter revenue lower than previous quarter (not YoY)")
    classification=("Strong" if score is not None and score>=75 else
                    "Good" if score is not None and score>=60 else
                    "Average" if score is not None and score>=40 else
                    "Weak" if score is not None else "Insufficient data")
    return {"annual_revenue_growth_pct":rev_g,"annual_net_income_growth_pct":profit_g,
            "operating_margin_pct":opm,"net_margin_pct":netm,"roe_pct":roe*100 if roe is not None else None,
            "debt_to_equity":debt_equity,"free_cash_flow":fcf,"trailing_pe":pe,
            "market_cap":num(info.get("marketCap")),"dividend_yield_pct":
            num(info.get("dividendYield"))*100 if num(info.get("dividendYield")) is not None else None,
            "fundamental_score":score,"score_coverage_pct":round(possible,1),
            "classification":classification,"red_flags":"; ".join(flags),
            "missing_data":"; ".join([k for k,v in {"revenue":revenue,"net_income":ni,"roe":roe,
            "debt":debt,"operating_cash_flow":ocf,"trailing_pe":pe}.items() if v is None])}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--eligible",default="eligible/eligible_stocks.csv")
    ap.add_argument("--annual-dir",default="data/fundamentals")
    ap.add_argument("--output-dir",default="output")
    ap.add_argument("--pause",type=float,default=1.0)
    args=ap.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    eligible=pd.read_csv(args.eligible,dtype=str).fillna("")
    if "nse_symbol" not in eligible.columns: raise SystemExit("Input CSV must contain nse_symbol")
    eligible=eligible[eligible.nse_symbol.str.strip()!=""].drop_duplicates("nse_symbol")
    annual_all=[]; quarter_all=[]; analysis=[]; issues=[]
    fetched=datetime.now(timezone.utc).isoformat(timespec="seconds")
    for _, item in eligible.iterrows():
        sym=item["nse_symbol"].strip()
        company=item.get("company_name",item.get("name",sym))
        ticker_symbol=sym+".NS"
        try:
            t=yf.Ticker(ticker_symbol)
            annual=t.financials
            quarterly=t.quarterly_financials
            balance=t.balance_sheet
            cashflow=t.cashflow
            info={}
            try: info=t.get_info() or {}
            except Exception as e: issues.append({"symbol":sym,"issue":"info_unavailable","detail":str(e)[:250]})
            # Attach balance-sheet and cash-flow fields to annual periods by matching date.
            ar=statement_rows(sym,company,annual,ANNUAL_ALIASES,"annual",fetched)
            qr=statement_rows(sym,company,quarterly,QUARTERLY_ALIASES,"quarterly",fetched)
            for r in ar:
                col=pd.Timestamp(r["period_end"])
                if balance is not None and not balance.empty:
                    matches=[c for c in balance.columns if pd.Timestamp(c).date()==col.date()]
                    if matches:
                        for fld, aliases in {"total_assets":["Total Assets"],"current_liabilities":["Current Liabilities"],
                                             "total_debt":["Total Debt","Long Term Debt"],
                                             "cash":["Cash And Cash Equivalents","Cash Cash Equivalents And Short Term Investments"]}.items():
                            r[fld]=first_value(balance,aliases,matches[0])
                if cashflow is not None and not cashflow.empty:
                    matches=[c for c in cashflow.columns if pd.Timestamp(c).date()==col.date()]
                    if matches:
                        for fld,aliases in {"operating_cash_flow":["Operating Cash Flow"],
                                            "capital_expenditure":["Capital Expenditure"]}.items():
                            r[fld]=first_value(cashflow,aliases,matches[0])
            annual_all.extend(ar); quarter_all.extend(qr)
            ar_sorted=sorted(ar,key=lambda x:x["period_end"],reverse=True)
            qr_sorted=sorted(qr,key=lambda x:x["period_end"],reverse=True)
            metrics=score_stock(ar_sorted,qr_sorted,info)
            analysis.append({"symbol":sym,"company_name":company,"yahoo_ticker":ticker_symbol,
                "retrieved_at_utc":fetched,"annual_periods_available":len(ar),
                "quarterly_periods_available":len(qr),"data_source":"Yahoo Finance via yfinance",
                "source_limitation":"Unofficial third-party feed; verify against NSE/BSE filings",
                **metrics})
            if not ar: issues.append({"symbol":sym,"issue":"annual_financials_unavailable","detail":"No annual statement returned"})
            if not qr: issues.append({"symbol":sym,"issue":"quarterly_results_unavailable","detail":"No quarterly statement returned"})
            if len(ar)<5: issues.append({"symbol":sym,"issue":"less_than_5_annual_periods","detail":str(len(ar))})
            if len(qr)<12: issues.append({"symbol":sym,"issue":"less_than_12_quarters","detail":str(len(qr))})
            LOG.info("%s: annual=%d quarterly=%d score=%s",sym,len(ar),len(qr),metrics["fundamental_score"])
        except Exception as e:
            LOG.exception("Failed %s",sym)
            issues.append({"symbol":sym,"issue":"ticker_fetch_failed","detail":str(e)[:500]})
            analysis.append({"symbol":sym,"company_name":company,"yahoo_ticker":ticker_symbol,
                "retrieved_at_utc":fetched,"data_source":"Yahoo Finance via yfinance",
                "source_limitation":"Fetch failed; no figures inferred","fundamental_score":None,
                "classification":"Insufficient data","red_flags":"","missing_data":"All fields"})
        time.sleep(args.pause)
    outdir=Path(args.output_dir); datadir=Path(args.annual_dir)
    outdir.mkdir(parents=True,exist_ok=True); datadir.mkdir(parents=True,exist_ok=True)
    annual_cols=["symbol","company_name","period_end","period_type","provider","retrieved_at_utc",
                 *ANNUAL_ALIASES.keys()]
    quarter_cols=["symbol","company_name","period_end","period_type","provider","retrieved_at_utc",
                  *QUARTERLY_ALIASES.keys()]
    pd.DataFrame(annual_all).reindex(columns=annual_cols).to_csv(datadir/"annual_financials.csv",index=False)
    pd.DataFrame(quarter_all).reindex(columns=quarter_cols).to_csv(datadir/"quarterly_results.csv",index=False)
    pd.DataFrame(analysis).to_csv(outdir/"fundamental_analysis.csv",index=False)
    pd.DataFrame(issues,columns=["symbol","issue","detail"]).to_csv(outdir/"fundamental_issues.csv",index=False)
    summary={"run_at_utc":fetched,"input_file":args.eligible,"eligible_symbols":len(eligible),
             "symbols_with_analysis_rows":len(analysis),"annual_rows":len(annual_all),
             "quarterly_rows":len(quarter_all),"symbols_with_score":sum(x.get("fundamental_score") is not None for x in analysis),
             "issue_count":len(issues),"provider":"Yahoo Finance via yfinance",
             "disclaimer":"Unofficial data feed; not exchange-certified or investment advice. Verify material figures against company filings."}
    (outdir/"fundamental_summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    print(json.dumps(summary,indent=2))

if __name__=="__main__": main()
