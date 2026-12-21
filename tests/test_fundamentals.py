import datetime as dt, sys, tempfile
from pathlib import Path
import openpyxl, pandas as pd
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).parent))
import fundamentals as f
import name_match as nm
from test_screener_fundamentals import make_xlsx

TODAY = dt.date(2026, 12, 21)
HEAD1 = ["S.No.", "Company", "Rs.", "P/E", "Ind PE", "Qtr Profit Var", "Qtr Sales Var", "Sales growth", "Profit growth",
         "Profit Var 3Yrs", "PEG", "RSI", "OPM", "Debt / Eq", "ROE", "CMP / Sales", "ROCE", "Int Coverage", "Rs.", "EV / EBITDA"]
HEAD2 = [None, None, "CMP"] + [None] * 15 + ["EPS 12M", None]


def screen_row(i, name, cmp_=100, pe=20, ind=30, qp=0.2, qs=0.1, sg=0.2, pg=0.2, p3=0.2, peg=0.9, rsi=50, opm=0.25,
               de=0.1, roe=0.2, cs=2, roce=0.25, ic=10, eps=5, ev=12):
    return [i, name, cmp_, pe, ind, qp, qs, sg, pg, p3, peg, rsi, opm, de, roe, cs, roce, ic, eps, ev]


def make_screen(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD1); ws.append(HEAD2)
    for r in rows:
        ws.append(r)
    wb.save(path)


def setup(t, eligible, screen_rows, workbooks=()):
    t = Path(t)
    (t / "screen").mkdir(); (t / "wb").mkdir()
    make_screen(t / "screen" / "Nifty_500_201226_data.xlsx", screen_rows)
    for fname, company in workbooks:
        make_xlsx(t / "wb" / fname, company)
    pd.DataFrame(eligible, columns=["name", "company_name", "nse_symbol"]).to_csv(t / "elig.csv", index=False)
    return t


def go(t, aliases=None):
    return f.run(t / "elig.csv", t / "screen", t / "wb", aliases_csv=aliases, today=TODAY)


def test_name_matcher_never_confuses_abb_with_abbott_and_flags_conflicts():
    pool = {1: "Abbott India", 2: "Narayana Hrudaya", 3: "Zydus Lifesci.", 4: "Zydus Wellness"}
    out = nm.match_names({"ABB": ["ABB India Limited"], "NH": ["Narayana Hrudayalaya Ltd."],
                          "ZY": ["Zydus Lifesciences Limited"], "ZW": ["Zydus Wellness Limited"]}, pool)
    assert out["ABB"]["id"] is None and out["ABB"]["method"] == "unmatched"
    assert out["NH"]["method"] == "abbreviation_unique" and out["NH"]["id"] == 2
    assert out["ZY"]["id"] == 3 and out["ZW"]["id"] == 4 and out["ZW"]["method"] == "exact_name"
    both = nm.match_names({"A": ["Narayana Hrudayalaya Ltd."], "B": ["Narayana Hrudayalaya Limited"]}, pool)
    assert both["A"]["id"] is None and both["B"]["id"] is None and "conflict" in both["A"]["method"]
    assert nm.match_names({"X": ["Foo"]}, {1: "Bar"}, {"Foo": "Bar"})["X"]["method"] == "reviewed_alias"


def test_read_screen_handles_two_header_rows_commas_percent_and_blank_group():
    with tempfile.TemporaryDirectory() as t:
        rows = [screen_row(1, "Alpha", cmp_="1,31,825"), screen_row(2, "Beta", eps=None, ev=None)]
        p = Path(t, "Nifty_500_201226.xlsx")
        make_screen(p, rows)
        df, notes = f.read_screen(p)
        assert df.loc[0, "cmp"] == 131825 and abs(df.loc[0, "roe_pct"] - 20) < 1e-9      # 0.2 -> 20 %
        assert df.loc[0, "pe"] == 20 and pd.isna(df.loc[1, "eps_12m"])
        kinds = {k for k, _ in notes}
        assert "percentages_rounded_to_whole_numbers" in kinds and "screen_rows_without_second_column_group" in kinds
        assert f.file_date(p) == dt.date(2026, 12, 20)


def test_every_eligible_stock_gets_a_row_and_nothing_is_added():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["Alpha Ltd.", "Alpha Limited", "ALPHA"], ["Ghost Ltd", "Ghost Limited", "GHOST"]],
                  [screen_row(1, "Alpha"), screen_row(2, "Extra Co 1"), screen_row(3, "Extra Co 2")])
        an, issues, summary, _, _ = go(t)
        assert list(an.symbol) == ["ALPHA", "GHOST"]
        ghost = an[an.symbol == "GHOST"].iloc[0]
        assert ghost.classification == "Insufficient data" and ghost.data_sources == "none" and pd.isna(ghost.fundamental_score)
        assert {"not_found_in_screen_file", "no_fundamental_data"} <= {i["issue"] for i in issues if i["symbol"] == "GHOST"}
        assert summary["status"] == "partial" and summary["not_in_any_file"] == ["GHOST"]


def test_abbreviated_names_match_but_are_reported_for_confirmation():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["Narayana Hrudayalaya Ltd.", "Narayana Hrudayalaya Limited", "NH"]], [screen_row(1, "Narayana Hrudaya")])
        an, issues, summary, _, _ = go(t)
        assert an.iloc[0].screen_company == "Narayana Hrudaya" and an.iloc[0].screen_match_method == "abbreviation_unique"
        assert any(i["issue"] == "name_matched_by_abbreviation_unique" for i in issues)
        assert summary["name_matches_to_confirm"]


def test_alias_file_resolves_a_different_name_and_missing_values_are_not_scored_as_zero():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["HDFC Asset Management", "HDFC Asset Management Company Limited", "HDFCAMC"]],
                  [screen_row(1, "HDFC AMC", sg=None, qp=None)])
        al = Path(t, "al.csv")
        pd.DataFrame({"eligible_name": ["HDFC Asset Management"], "source_name": ["HDFC AMC"]}).to_csv(al, index=False)
        an, _, _, _, _ = go(t, al)
        r = an.iloc[0]
        assert r.screen_match_method == "reviewed_alias"
        full = f.score_screen({"sales_growth_pct": 20, "q_profit_var_pct": 20, "profit_var_3y_pct": 20, "roe_pct": 20, "roce_pct": 25,
                               "opm_pct": 25, "debt_to_equity": 0.1, "interest_coverage": 10, "pe": 20, "industry_pe": 30, "peg": 0.9})
        assert full == (100.0, 100.0)
        assert r.scr_score_coverage_pct == 80.0 and r.fundamental_score == 100.0       # two components skipped, not zeroed


def test_financial_companies_skip_margin_and_leverage_points():
    m = {"sales_growth_pct": 20, "q_profit_var_pct": 20, "profit_var_3y_pct": 20, "roe_pct": 20, "roce_pct": 3,
         "opm_pct": 90, "debt_to_equity": 8, "interest_coverage": 1.2, "pe": 8, "industry_pe": 15, "peg": 0.5}
    assert f.score_screen(m, financial=True) == (100.0, 65.0)
    assert f.score_screen(m)[0] < 100


def test_pe_inconsistency_and_label_for_limited_data():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["Alpha Bank Ltd", "Alpha Bank Limited", "ALPHA"]], [screen_row(1, "Alpha Bank", pe=30, cmp_=100, eps=2)])
        an, issues, _, _, _ = go(t)
        assert any(i["issue"] == "pe_inconsistent_with_eps" for i in issues)
        assert an.iloc[0].classification.endswith("(limited data)")


def test_company_workbook_takes_precedence_and_is_matched_by_name():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["Acme Ltd.", "Acme Limited", "ACME"]], [screen_row(1, "Acme")], workbooks=[("export1.xlsx", "ACME LTD"), ("other.xlsx", "UNLISTED LTD")])
        an, issues, summary, ann, qtr = go(t)
        r = an.iloc[0]
        assert r.score_basis == "company workbook" and r.data_sources == "screen + workbook" and r.workbook_file == "export1.xlsx"
        assert pd.notna(r.wb_score) and pd.notna(r.scr_score) and len(ann) == 1
        assert any(i["issue"] == "workbooks_not_matched_to_eligible_stocks" for i in issues)
        assert summary["workbooks_matched"] == 1


def test_newest_dated_screen_file_is_used_and_stale_file_is_flagged():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        for name in ("Nifty_500_091126_data.xlsx", "Nifty_500_201226_data.xlsx", "Nifty_500_011226_data.xlsx"):
            make_screen(d / name, [screen_row(1, "Alpha")])
        best, notes = f.pick_screen_file(d, TODAY)
        assert best.name == "Nifty_500_201226_data.xlsx" and {k for k, _ in notes} == {"several_screen_files"}
        best, notes = f.pick_screen_file(d, dt.date(2027, 2, 1))
        assert "stale_screen_file" in {k for k, _ in notes}


def test_nothing_to_read_stops_with_a_clear_message():
    with tempfile.TemporaryDirectory() as t:
        t = Path(t); (t / "screen").mkdir(); (t / "wb").mkdir()
        pd.DataFrame([["A", "A Ltd", "A"]], columns=["name", "company_name", "nse_symbol"]).to_csv(t / "elig.csv", index=False)
        try:
            f.run(t / "elig.csv", t / "screen", t / "wb", today=TODAY)
        except SystemExit as e:
            assert "STOPPED" in str(e)
        else:
            raise AssertionError("should have stopped")


def test_reliance_is_not_rec_and_mm_is_not_mm_finance():
    pool = {1: "REC", 2: "Reliance Industries", 3: "Reliance Power", 4: "Mahindra & Mahindra", 5: "M & M Fin. Serv.", 6: "Reliance Infra."}
    out = nm.match_names({"RELIANCE": ["Reliance Industries Limited"], "REC": ["REC Limited"],
                          "M&M": ["Mahindra & Mahindra Limited"], "M&MFIN": ["Mahindra & Mahindra Financial Services Limited"],
                          "RPOWER": ["Reliance Power Limited"]}, pool)
    assert out["RELIANCE"]["id"] == 2 and out["REC"]["id"] == 1 and out["RPOWER"]["id"] == 3
    assert out["M&M"]["id"] == 4 and out["M&M"]["method"] == "exact_name"
    assert out["M&MFIN"]["id"] is None                      # same company as pool #5, but never guessed: needs an alias
    out2 = nm.match_names({"M&MFIN": ["Mahindra & Mahindra Financial Services Limited"]}, pool,
                          {"Mahindra & Mahindra Financial Services Limited": "M & M Fin. Serv."})
    assert out2["M&MFIN"]["id"] == 5 and out2["M&MFIN"]["method"] == "reviewed_alias"
    short = nm.match_names({"X": ["Reliance Inds."]}, {1: "Reliance Infrastructure"})
    assert short["X"]["id"] is None                          # 'Inds.' does not abbreviate 'Infrastructure'


def test_symbols_link_exactly_or_by_punctuation_never_by_prefix():
    links = f.link_symbols(["RELIANCE", "RECLTD", "M&M", "BAJAJ-AUTO"], ["reliance", "RECLTD", "M-M", "BAJAJAUTO", "REC", "TCS"])
    assert links["reliance"] == ("RELIANCE", "exact") and links["RECLTD"] == ("RECLTD", "exact")
    assert links["M-M"] == ("M&M", "punctuation_normalised") and links["BAJAJAUTO"] == ("BAJAJ-AUTO", "punctuation_normalised")
    assert links["REC"][0] is None and links["TCS"][0] is None
    assert f.link_symbols(["A-B", "AB"], ["A.B"])["A.B"] == (None, "ambiguous")


def test_technical_file_is_joined_by_symbol_and_extra_symbols_are_reported_not_added():
    with tempfile.TemporaryDirectory() as t:
        t = setup(t, [["Alpha Ltd.", "Alpha Limited", "ALPHA"], ["Beta Ltd", "Beta Limited", "BETA-X"]],
                  [screen_row(1, "Alpha"), screen_row(2, "Beta")])
        tech = pd.DataFrame({"symbol": ["ALPHA", "BETAX", "OUTSIDER"], "close": [100.0, 100.0, 5.0], "rsi14": [50, 60, 70]})
        tp = Path(t, "tech.csv"); tech.to_csv(tp, index=False)
        an, issues, _, _, _ = f.run(t / "elig.csv", t / "screen", t / "wb", technical_csv=tp, today=TODAY)
        kinds = {(i["symbol"], i["issue"]) for i in issues}
        assert ("OUTSIDER", "technical_symbol_not_in_eligible_list") in kinds
        assert ("BETA-X", "technical_symbol_matched_by_punctuation_normalised") in kinds
        combined = f.combine_with_technical(an, tech)
        assert sorted(combined["eligible_symbol"]) == ["ALPHA", "BETA-X"] and "rsi14" in combined and "fundamental_score" in combined
