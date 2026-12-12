"""Run Chartink scans and Screener.in screens, save CSV."""
import csv
import os
import re
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

C = "https://chartink.com/screener/"
CHARTINK = {
    "Early Momentum": C + "scanner-1-early-momentum",
    "VCP Breakout": C + "scanner-2-vcp-breakout-scanner",
    "Smallcap Multibagger": C + "scanner-3-small-cap-multibagger-finder",
    "High Volume Breakout": C + "scanner-4-high-volume-breakout-scanner",
    "Swing Bullish Setup": C + "swing-trade-bullish-setup-chatgpt",
    "Consolidation Breakout": C + "latest-consolidation-breakout-setup",
}

S = "https://www.screener.in/screens/"
SCREENER = {
    "Big Volume Breakout": S + "3922522/big-volume-breakout-scan/",
    "High Probability": S + "3788530/my-recommended-high-probability-screener-8090-q/",
    "Fundamentally Strong": S + "3425459/fundamentally-strong-stocks/",
    "Multibagger Stocks": S + "3160684/multibagger-stocks/",
    "Sales Profit Growth": S + "2871033/sales-profit-growth-stocks-with-good-returns/",
    "Strong Stocks": S + "2585613/strong-stocks/",
    "Long Term Stocks": S + "2370115/long-term-stocks/",
}


def run_chartink(page, url):
    """Open the scan and capture the data the page receives when it runs."""
    results = []

    def capture(response):
        if "process" in response.url and response.request.method == "POST":
            try:
                body = response.json()
            except Exception:
                return
            if isinstance(body, dict) and isinstance(body.get("data"), list):
                results.append(body["data"])

    page.on("response", capture)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        if not results:  # scan did not start by itself
            page.get_by_text(re.compile(r"run scan", re.I)).first.click(timeout=15000)
            page.wait_for_timeout(8000)
    finally:
        page.remove_listener("response", capture)

    if not results:
        raise RuntimeError("no scan data captured")

    return [
        {
            "symbol": r.get("nsecode") or r.get("bsecode"),
            "name": r.get("name"),
            "price": r.get("close"),
            "change_pct": r.get("per_chg"),
            "volume": r.get("volume"),
        }
        for r in results[-1]
    ]


def run_screener(page, url):
    """Read the results table, page by page."""
    rows, seen = [], set()
    for number in range(1, 101):
        response = page.goto(url if number == 1 else f"{url}?page={number}", wait_until="domcontentloaded", timeout=60000)
        if response.status >= 400:
            if number == 1:
                raise RuntimeError(f"HTTP {response.status}")
            break
        if "/login" in page.url or "/register" in page.url:
            if number == 1:
                raise RuntimeError("Screener asked for login")
            print("  Only the first page saved. Add the login secrets to get all pages.")
            break

        found = page.evaluate("""() => {
            const table = document.querySelector('table.data-table') || document.querySelector('table');
            if (!table) return [];
            const clean = el => el.innerText.replace(/\\s+/g, ' ').trim();
            const heads = [...table.querySelectorAll('tr th')].map(clean);
            const out = [];
            for (const tr of table.querySelectorAll('tr')) {
                const link = tr.querySelector('a[href^="/company/"]');
                if (!link) continue;
                const row = {symbol: link.getAttribute('href').split('/')[2], name: clean(link)};
                [...tr.querySelectorAll('td')].forEach((td, i) => {
                    if (i > 1 && heads[i]) row[heads[i]] = clean(td);
                });
                out.push(row);
            }
            return out;
        }""")

        new = [r for r in found if r["symbol"] not in seen]
        if not new:
            break
        seen.update(r["symbol"] for r in new)
        rows.extend(new)
        page.wait_for_timeout(2000)  # be gentle with the site
    return rows


def save(path, rows):
    if not rows:
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    out = Path("results") / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    combined = {}

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            "browser_profile", headless=True)
        page = browser.new_page()

        email = os.environ.get("SCREENER_EMAIL")
        print("Screener secrets found" if email else "Screener secrets NOT set")
        if email:
            page.goto("https://www.screener.in/login/")
            page.fill("input[name=username]", email)
            page.fill("input[name=password]", os.environ.get("SCREENER_PASSWORD", ""))
            page.press("input[name=password]", "Enter")
            page.wait_for_timeout(5000)
            print("Screener login failed" if "/login" in page.url else "Screener login OK")

        jobs = [("Chartink", n, u, run_chartink) for n, u in CHARTINK.items()]
        jobs += [("Screener", n, u, run_screener) for n, u in SCREENER.items()]

        for source, name, url, runner in jobs:
            print(f"{source}: {name}")
            try:
                rows = runner(page, url)
            except Exception as error:
                print(f"  FAILED: {error}")
                continue
            print(f"  {len(rows)} stocks")
            label = f"{source} - {name}"
            save(out / f"{label}.csv", rows)
            for r in rows:
                if not r["symbol"]:
                    continue
                item = combined.setdefault(r["symbol"], {"symbol": r["symbol"], "name": r["name"], "scans": []})
                if label not in item["scans"]:
                    item["scans"].append(label)
        browser.close()

    summary = sorted(combined.values(), key=lambda x: -len(x["scans"]))
    save(out / "ALL_STOCKS.csv", [
        {"symbol": x["symbol"], "name": x["name"], "scan_count": len(x["scans"]), "scans": "; ".join(x["scans"])}
        for x in summary
    ])
    print(f"\nDone. CSV files are in {out.resolve()}")


if __name__ == "__main__":
    main()
