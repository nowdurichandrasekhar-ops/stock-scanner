"""Build a dated eligible_stocks.csv from latest/ALL_STOCKS.csv (Phases 1-3 in one run).
Writes to a temporary folder first and publishes only if every source row has a final
disposition, so a failed run never overwrites earlier results."""
import argparse, csv, glob, json, shutil, sys, tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import eligibility, ingest, mapping

NSE_BSE_MAX_AGE_DAYS = 35     # exchange security lists must be refreshed about monthly
AMFI_MAX_AGE_DAYS = 200       # an AMFI list covers a half-year; stop once the next is due
BASE = ["row_number", "name", "company_name", "isin", "nse_symbol", "nse_series",
        "bse_code", "bse_group", "amfi_category"]


def check_manifest(path, today):
    try:
        m = json.loads(Path(path).read_text())
        nse, bse = (date.fromisoformat(m[k]) for k in ("nse_equity_list", "bse_equity_list"))
        amfi = date.fromisoformat(m["amfi_period_end"])
    except (OSError, ValueError, KeyError) as e:
        raise ingest.SourceError(f"reference manifest unusable ({e})")
    for label, d, limit in (("NSE list", nse, NSE_BSE_MAX_AGE_DAYS), ("BSE list", bse, NSE_BSE_MAX_AGE_DAYS),
                            ("AMFI list", amfi, AMFI_MAX_AGE_DAYS)):
        if (today - d).days > limit:
            raise ingest.SourceError(f"{label} is out of date ({d}); download the new file and update the manifest")
    return m


def write_csv(path, fields, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def build(source, ref, outroot, today, run_date=None):
    check_manifest(Path(ref) / "MANIFEST.json", today)
    amfi_files = sorted(glob.glob(f"{ref}/AverageMarketCapitalization*.pdf"))
    if not amfi_files:
        raise ingest.SourceError("no AMFI PDF in the reference folder")
    run_date = run_date or today.isoformat()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        rows, audit = ingest.run(source, tmp)
        aliases = {}
        alias_file = Path("data/aliases.csv")
        if alias_file.exists():
            aliases = {r["name"]: r["isin"] for r in mapping.read(alias_file, ["name", "isin"])}
        master = mapping.load_master(f"{ref}/EQUITY_L.csv", f"{ref}/Equity.csv")
        mapped = mapping.map_rows(rows, master, aliases)
        amfi = eligibility.read_amfi(amfi_files[-1])
        for r in mapped:
            r["amfi_category"], r["exclusion_reason"] = eligibility.decide(r, amfi)
            r["surveillance_check"] = "ASM_GSM_not_checked"
        keep = [r for r in mapped if not r["exclusion_reason"]]
        drop = [r for r in mapped if r["exclusion_reason"]]
        if len(keep) + len(drop) != len(rows) or not keep:
            raise ingest.SourceError("reconciliation failed: not every source row has a disposition")
        write_csv(tmp / "eligible_stocks.csv", BASE + ["surveillance_check"], keep)
        write_csv(tmp / "excluded_stocks.csv", BASE + ["exclusion_reason"], drop)
        write_csv(tmp / "mapping_audit.csv", mapping.FIELDS, mapped)
        audit.update(run_date=run_date, amfi_file=Path(amfi_files[-1]).name,
                     eligible=len(keep), excluded=len(drop), reference_manifest=json.loads(
                         Path(ref, "MANIFEST.json").read_text()))
        (tmp / "source_audit.json").write_text(json.dumps(audit, indent=2) + "\n")
        dest, latest = Path(outroot) / run_date, Path(outroot) / "latest"
        for target in (dest, latest):
            target.mkdir(parents=True, exist_ok=True)
            for f in tmp.iterdir():
                shutil.copyfile(f, target / f.name)
    return audit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="latest/ALL_STOCKS.csv")
    ap.add_argument("--ref", default="data/reference")
    ap.add_argument("--outdir", default="eligibility")
    ap.add_argument("--date", help="override run date YYYY-MM-DD (default: today, IST)")
    a = ap.parse_args()
    today = date.fromisoformat(a.date) if a.date else datetime.now(ZoneInfo("Asia/Kolkata")).date()
    try:
        audit = build(a.input, a.ref, a.outdir, today)
    except (ingest.SourceError, OSError) as e:
        sys.exit(f"STOPPED: {e}")
    print(f"{audit['run_date']}: {audit['eligible']} eligible, {audit['excluded']} excluded of {audit['data_rows']} rows")


if __name__ == "__main__":
    main()
