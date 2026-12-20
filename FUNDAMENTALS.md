# Fundamental analysis add-on

This is an independent stage for `nowdurichandrasekhar-ops/stock-scanner`. It reads
`eligible/eligible_stocks.csv` and uses its `nse_symbol` column to query Yahoo Finance
tickers (`SYMBOL.NS`). It does not edit or invoke the existing technical scanner.

## Outputs
- `data/fundamentals/annual_financials.csv`
- `data/fundamentals/quarterly_results.csv`
- `output/fundamental_analysis.csv`
- `output/fundamental_issues.csv`
- `output/fundamental_summary.json`

## Manual local run
```bash
pip install -r requirements-fundamentals.txt
python src/fundamental_analysis.py
```

## Automation
`.github/workflows/fundamentals.yml` runs weekdays at 19:15 IST and can also
be started from Actions > Fundamental analysis > Run workflow. Repository
Settings > Actions > General must permit workflows to have read/write access
to repository contents for output commits.

## Data quality limitations
Yahoo Finance through yfinance is an unofficial third-party data interface,
not an exchange-certified API. Coverage and row labels vary by company. Five
annual periods and 12 quarterly periods are targets, not guarantees. Missing
values remain blank and are recorded in `fundamental_issues.csv`. The current
version does not claim to provide promoter pledge, FII/DII ownership, industry
P/E, or intrinsic value because the chosen feed does not reliably expose those
fields. Verify material numbers against company filings on NSE/BSE.

The score is a transparent screening aid, not a buy/sell recommendation.
Available components are rescaled to 100; `score_coverage_pct` is the sum of
the maximum points for available components (out of 100). Do not compare scores
without checking coverage and missing-data notes.
