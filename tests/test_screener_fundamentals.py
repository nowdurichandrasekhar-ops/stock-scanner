import datetime as dt, sys, tempfile
from pathlib import Path
import openpyxl, pandas as pd
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
import screener_fundamentals as sf

TODAY = dt.date(2026, 12, 20)
YEARS = [dt.datetime(2021 + i, 3, 31) for i in range(6)]                       # FY21..FY26
QTRS = [dt.datetime(2025, 6, 30), dt.datetime(2025, 9, 30), dt.datetime(2025, 12, 31), dt.datetime(2026, 3, 31),
        dt.datetime(2026, 6, 30), dt.datetime(2026, 9, 30)]
SALES = [100.0, 110.0, 121.0, 133.1, 146.41, 161.051]                           # +10% a year


def make_xlsx(path, company="ACME LTD", qtr_dates=QTRS, rep_op=None, price=200.0, mcap=2000.0, sales=SALES):
    wb = openpyxl.Workbook()
    wb.active.title = "Summary"
    ws = wb.create_sheet("Data Sheet")
    rows = [["COMPANY NAME", company], ["META"], ["Number of shares"], ["Face Value", 10], ["Current Price", price],
            ["Market Capitalization", mcap], [], ["PROFIT & LOSS"], ["Report Date", *YEARS]]
    op = [0.2 * s for s in sales]
    pbt = [o + 5 - 8 - 2 for o in op]                                            # other income 5, dep 8, interest 2
    rows += [["Sales", *sales], ["Other Income", *[5.0] * 6], ["Depreciation", *[8.0] * 6], ["Interest", *[2.0] * 6],
             ["Profit before tax", *pbt], ["Net profit", *[0.75 * p for p in pbt]], ["Dividend Amount", *[3.0] * 6], [],
             ["Quarters"], ["Report Date", *qtr_dates]]
    qs = [30.0, 32.0, 31.0, 33.0, 34.0, 36.0]
    qpbt = [0.2 * s + 5 - 8 - 2 for s in qs]
    rows += [["Sales", *qs], ["Other Income", *[5.0] * 6], ["Depreciation", *[8.0] * 6], ["Interest", *[2.0] * 6],
             ["Profit before tax", *qpbt], ["Net profit", *[0.75 * p for p in qpbt]]]
    if rep_op is not None:
        rows.append(["Operating Profit", *rep_op])
    rows += [[], ["BALANCE SHEET"], ["Report Date", *YEARS], ["Equity Share Capital", *[10.0] * 6],
             ["Reserves", *[90.0, 100.0, 110.0, 120.0, 130.0, 140.0]], ["Borrowings", *[20.0] * 6],
             ["Other Liabilities", *[30.0] * 6], ["Total", *[150.0] * 6], ["Net Block", *[100.0] * 6],
             ["Other Assets", *[50.0] * 6], ["Total", *[150.0] * 6], ["Receivables", *[10.0] * 6],
             ["Inventory", *[20.0] * 6], ["Cash & Bank", *[15.0] * 6], ["No. of Equity Shares", *[1e8] * 6], [],
             ["CASH FLOW:"], ["Report Date", *YEARS], ["Cash from Operating Activity", *[15.0] * 6],
             ["Cash from Investing Activity", *[-10.0] * 6], ["Cash from Financing Activity", *[-3.0] * 6],
             ["Net Cash Flow", *[2.0] * 6], [], ["PRICE:", *[50.0, 60.0, 70.0, 80.0, 90.0, 100.0]]]
    for r in rows:
        ws.append(r)
    wb.save(path)


def read(**kw):
    with tempfile.TemporaryDirectory() as t:
        p = Path(t, "a.xlsx")
        make_xlsx(p, **kw)
        return sf.read_workbook(p)


def test_reads_sections_and_duplicate_total_rows():
    b = read()
    assert b["company"] == "ACME LTD" and b["meta"]["current price"] == 200.0
    assert len(b["annual"]) == 6 and len(b["quarterly"]) == 6
    assert b["annual"]["total_liabilities"].iloc[-1] == 150.0 and b["annual"]["total_assets"].iloc[-1] == 150.0
    assert b["annual"]["price"].iloc[-1] == 100.0


def test_figures_match_hand_calculation():
    row, issues, a, q = sf.analyse(read(), TODAY)
    op = 0.2 * 161.051
    pbt = op + 5 - 8 - 2
    assert abs(row["operating_profit_cr"] - op) < 1e-9
    assert abs(row["opm_pct"] - 20.0) < 1e-9
    assert abs(row["expenses_cr"] - (161.051 - op)) < 1e-9
    assert abs(row["net_profit_cr"] - 0.75 * pbt) < 1e-9
    assert abs(row["eps"] - 0.75 * pbt / 10) < 1e-9                              # 10 crore shares
    assert abs(row["roe_pct"] - 0.75 * pbt / ((130 + 10 + 140 + 10) / 2) * 100) < 1e-9
    assert abs(row["roce_pct"] - (pbt + 2) / (150 + 20) * 100) < 1e-9
    assert abs(row["debt_to_equity"] - 20 / 150) < 1e-12
    assert abs(row["sales_growth_yoy_pct"] - 10.0) < 1e-9
    assert abs(row["sales_cagr_5y_pct"] - 10.0) < 1e-9 and row["sales_cagr_9y_pct"] is None
    pat3 = sum(0.75 * (0.2 * x + 5 - 8 - 2) for x in SALES[-3:])
    assert abs(row["cfo_to_pat_3y"] - 45 / pat3) < 1e-9
    assert abs(row["dividend_yield_pct"] - 3 / 2000 * 100) < 1e-12
    assert row["industry_pe"] is None


def test_quarterly_yoy_and_ttm_use_dates_not_positions():
    row, _, _, q = sf.analyse(read(), TODAY)
    assert abs(row["q_sales_yoy_pct"] - (36 / 32 - 1) * 100) < 1e-9                # Sep-26 vs Sep-25
    assert abs(row["q_sales_qoq_pct"] - (36 / 34 - 1) * 100) < 1e-9
    assert row["ttm_sales_cr"] == 31 + 33 + 34 + 36
    gap = [QTRS[0], QTRS[1], QTRS[2], QTRS[3], QTRS[4], dt.datetime(2027, 6, 30)]    # a missing quarter
    row2, _, _, _ = sf.analyse(read(qtr_dates=gap), dt.date(2027, 7, 1))
    assert row2["ttm_sales_cr"] is None and row2["pe_ttm"] is None


def test_growth_and_cagr_refuse_meaningless_bases():
    assert sf.growth(120, 100) == 20 and sf.growth(10, 0) is None and sf.growth(10, -5) is None
    loss = [-10.0, 5.0, 8.0, 9.0, 10.0, 11.0]
    assert sf.cagr(pd.Series(loss, index=[x.date() for x in YEARS]), 5) is None


def test_quality_checks_flag_inconsistent_data_and_staleness():
    wrong = [0.2 * s + 50 for s in [30.0, 32.0, 31.0, 33.0, 34.0, 36.0]]
    _, issues, _, _ = sf.analyse(read(rep_op=wrong), TODAY)
    assert "operating_profit_identity_mismatch" in {k for k, _ in issues}
    _, issues, _, _ = sf.analyse(read(), dt.date(2027, 6, 1))
    assert "stale_quarterly_results" in {k for k, _ in issues}
    _, issues, _, _ = sf.analyse(read(), TODAY, technical_close=100.0)              # price 200 vs close 100
    assert "price_differs_from_market_close" in {k for k, _ in issues}


def test_score_is_withheld_when_coverage_is_low():
    with tempfile.TemporaryDirectory() as t:
        p = Path(t, "a.xlsx"); make_xlsx(p)
        wb = sf.read_workbook(p)
        wb["annual"] = wb["annual"].iloc[-1:]                                        # a single year, no history
        wb["quarterly"] = wb["quarterly"].iloc[0:0]
        row, issues, _, _ = sf.analyse(wb, TODAY)
        assert row["fundamental_score"] is None and row["classification"] == "Insufficient data"
        assert "score_withheld" in {k for k, _ in issues}


def test_publish_writes_every_file():
    with tempfile.TemporaryDirectory() as t:
        sf.publish({(f"{t}/a", "x.csv"): pd.DataFrame({"c": [1]}), (f"{t}/b", "s.json"): "{}\n"})
        assert Path(t, "a/x.csv").exists() and Path(t, "b/s.json").read_text() == "{}\n"
        assert not list(Path(t).rglob(".*.tmp"))
