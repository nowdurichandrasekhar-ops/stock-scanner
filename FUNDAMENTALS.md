# Fundamental analysis (Screener exports)

Replaces the old Yahoo Finance version. Only stocks in `eligible/eligible_stocks.csv` are analysed; stocks that appear
only in the supplied files are listed in the issues file and ignored, never added.

## Inputs (downloaded by hand from Screener)
- `data/screen/` : a screen export covering many stocks (e.g. Nifty 500). The file name should carry the download date as
  ddmmyy (`Nifty_500_201226_data.xlsx`); the newest dated file is used and a file older than 10 days is flagged.
- `data/screener/` : optional per-company "Export to Excel" workbooks for the eligible stocks (full statements and trends).
- `data/name_aliases.csv` : optional, columns `eligible_name,source_name`, to settle names the script will not guess.

## Name matching (names only; never column A)
1. exact (ignoring Ltd/Limited, punctuation, '&' = 'and'); 2. reviewed alias; 3. unique abbreviation: both names have the
same number of words, the first word matches exactly (or by a prefix of 5+ letters) and later words are truncations.
So REC is not Reliance, ABB is not Abbott, and Mahindra & Mahindra is not Mahindra & Mahindra Financial Services (M & M
Fin. Serv.). Anything ambiguous or unmatched is reported, and abbreviation matches are listed for you to confirm.
Technical-file symbols are linked to eligible symbols exactly or with punctuation removed (M&M = M-M), never by prefix.

## Outputs (`output/`)
`fundamental_analysis.csv` (one row per eligible stock: `scr_*` columns from the screen, `wb_*` from the workbook),
`fundamental_issues.csv`, `fundamental_summary.json`; `data/fundamentals/annual_financials.csv`, `quarterly_results.csv`
(workbooks only). With `--technical output/technical_indicators.csv`, also `fundamental_technical_combined.csv`
(run locally; the technical file lives only in the Codespace).

## Score
Screen basis: ten components, 100 points; workbook basis: ten components, 100 points. Components with no data are skipped, not
zeroed; the score is withheld below 60% coverage and labelled "(limited data)" below 80%. For banks, NBFCs, insurers,
AMCs, exchanges and similar names, margin, leverage, ROCE and interest-cover points are skipped. The workbook score is used
when a workbook exists, else the screen score (`score_basis`). A screening aid, not advice.

## Known limits of the screen export
Percentages are whole numbers (rounded); P/E uses Screener's own profit definition and can differ from price/EPS;
growth columns are mixed (1-year and 3-year); no dividend yield, book value, sales or operating profit in rupees,
balance sheet or cash flow, and no industry-wise peer detail beyond industry P/E. Keep the repository private.

## Run locally
    pip install -r requirements-screener.txt
    python -m pytest -q tests
    python src/fundamentals.py --technical output/technical_indicators.csv
