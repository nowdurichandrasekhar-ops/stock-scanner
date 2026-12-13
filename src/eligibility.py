"""Phase 3: keep AMFI large/mid caps; give every other row an exclusion reason."""
import argparse, collections, csv, os, re, sys
from pathlib import Path
from ingest import SourceError
from mapping import tokens

ISIN = re.compile(r"INE[0-9A-Z]{9}")


def read_amfi(pdf_path):
    import pdfplumber
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                for c in table:
                    if not c[0] or not c[0].strip().isdigit():
                        continue
                    found = ISIN.search((c[2] or "").replace(" ", ""))
                    rows.append({"rank": int(c[0]), "name": " ".join((c[1] or "").split()),
                                 "isin": found.group(0) if found else "",
                                 "nse_symbol": (c[5] or "").strip(),
                                 "category": " ".join((c[-1] or "").split())})
    validate(rows)
    return rows


def validate(rows):
    top = {r["rank"]: r for r in rows if r["rank"] <= 250}
    good = len(top) == 250 and all(
        r["isin"] and r["category"] == ("Large Cap" if n <= 100 else "Mid Cap")
        for n, r in top.items())
    if not good:
        raise SourceError("AMFI file: ranks 1-250 are incomplete or inconsistent")


def decide(row, amfi):
    """Return (amfi_category, exclusion_reason). An empty reason means eligible."""
    if re.search(r"\b(ETF|REIT|InvIT)\b", row["name"], re.I):
        return "", "not_ordinary_equity"
    if row["mapping_status"] != "matched":
        return "", "unmatched_excluded_by_user"
    top = [a for a in amfi if a["rank"] <= 250]
    hit = next((a for a in top if a["isin"] == row["isin"]), None)
    if not hit:
        # same company under a different ISIN: do not guess either way
        near = next((a for a in top if (row["nse_symbol"] and a["nse_symbol"] == row["nse_symbol"])
                     or tokens(a["name"]) == tokens(row["company_name"])), None)
        if near:
            return near["category"], "review_isin_mismatch"
        other = next((a for a in amfi if a["isin"] == row["isin"]), None)
        if other:
            return other["category"], "small_cap"
        return "", "not_in_amfi_large_or_mid"
    if row["nse_series"] in ("BE", "BZ") or row["bse_group"] in ("T", "XT", "Z", "ZP"):
        return hit["category"], "restricted_trading_segment"
    if row["bse_group"] in ("M", "MT", "MS", "TS"):
        return hit["category"], "sme"
    return hit["category"], ""


def write(path, fields, rows):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mapping", default="output/mapping_audit.csv")
    ap.add_argument("--amfi", default="data/reference/AverageMarketCapitalization30Jun2026.pdf")
    ap.add_argument("--outdir", default="output")
    a = ap.parse_args()
    try:
        with open(a.mapping, encoding="utf-8", newline="") as f:
            mapped = list(csv.DictReader(f))
        amfi = read_amfi(a.amfi)
    except (OSError, SourceError) as e:
        sys.exit(f"STOPPED: {e}")
    for r in mapped:
        r["amfi_category"], r["exclusion_reason"] = decide(r, amfi)
        r["surveillance_check"] = "ASM_GSM_not_checked"
    base = ["row_number", "name", "company_name", "isin", "nse_symbol", "nse_series",
            "bse_code", "bse_group", "amfi_category"]
    keep = [r for r in mapped if not r["exclusion_reason"]]
    drop = [r for r in mapped if r["exclusion_reason"]]
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    write(out / "eligible_stocks.csv", base + ["surveillance_check"], keep)
    write(out / "excluded_stocks.csv", base + ["exclusion_reason"], drop)
    print(len(mapped), "rows:", len(keep), "eligible,", len(drop), "excluded")
    print(dict(collections.Counter(r["exclusion_reason"] for r in drop)))
    for r in keep:
        print(f"{r['amfi_category']}: {r['company_name']}")
    for r in drop:
        if r["exclusion_reason"] in ("review_isin_mismatch", "restricted_trading_segment", "sme"):
            print("CHECK", r["name"], r["exclusion_reason"])


if __name__ == "__main__":
    main()
