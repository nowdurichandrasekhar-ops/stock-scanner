"""Build the dated eligible/excluded lists from latest/ALL_STOCKS.csv (column B names only),
the NSE and BSE masters, and the AMFI categorisation. Writes nothing unless every check passes."""
import argparse, csv, json, os, shutil, subprocess, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import eligibility, ingest, mapping

IST = ZoneInfo("Asia/Kolkata")
MAX_AGE_DAYS = {"nse": 30, "bse": 30, "amfi": 200}  # warn, do not fail: files are downloaded by hand
BASE = ["row_number", "name", "company_name", "isin", "nse_symbol", "nse_series",
        "bse_code", "bse_group", "amfi_category"]


def file_age_days(path, now):
    """Age since the file was last committed (falls back to file time outside git)."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cI", "--", str(path)],
                             capture_output=True, text=True, check=True).stdout.strip()
        when = datetime.fromisoformat(out) if out else None
    except (OSError, subprocess.CalledProcessError):
        when = None
    when = when or datetime.fromtimestamp(Path(path).stat().st_mtime, IST)
    return (now - when).days


def build(source, nse, bse, aliases_path, amfi, outdir, day, now=None):
    now = now or datetime.now(IST)
    outdir = Path(outdir)
    with tempfile.TemporaryDirectory() as tmp:
        _, audit = ingest.run(source, tmp, session_date=None)
    rows = ingest.parse(Path(source).read_bytes())
    aliases = {}
    if aliases_path and os.path.exists(aliases_path):
        aliases = {r["name"]: r["isin"] for r in mapping.read(aliases_path, ["name", "isin"])}
    mapped = mapping.map_rows(rows, mapping.load_master(nse, bse), aliases)
    for r in mapped:
        r["amfi_category"], r["exclusion_reason"] = eligibility.decide(r, amfi)
        r["surveillance_check"] = "ASM_GSM_not_checked"
    keep = [r for r in mapped if not r["exclusion_reason"]]
    drop = [r for r in mapped if r["exclusion_reason"]]
    # --- validation: every row has exactly one disposition, and the list is not empty
    if len(keep) + len(drop) != len(rows) or {r["row_number"] for r in mapped} != {r["row_number"] for r in rows}:
        raise ingest.SourceError("row reconciliation failed")
    if not keep:
        raise ingest.SourceError("no eligible stocks produced; refusing to publish")
    to_review = [r for r in drop if r["exclusion_reason"] == "review_isin_mismatch"]
    summary = {"build_date": day, "built_at": now.isoformat(timespec="seconds"),
               "source": {k: audit[k] for k in ("source_file", "sha256", "git_commit_sha", "data_rows")},
               "eligible": len(keep), "excluded": len(drop),
               "exclusion_reasons": {k: sum(r["exclusion_reason"] == k for r in drop)
                                     for k in sorted({r["exclusion_reason"] for r in drop})},
               "needs_manual_review": [r["name"] for r in to_review],
               "amfi_stock_count": len(amfi), "surveillance": "ASM/GSM lists not checked"}
    outdir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=outdir))
    try:
        files = {f"eligible_stocks_{day}.csv": (BASE + ["surveillance_check"], keep),
                 f"excluded_stocks_{day}.csv": (BASE + ["exclusion_reason"], drop),
                 f"mapping_audit_{day}.csv": (mapping.FIELDS, mapped)}
        for name, (fields, data) in files.items():
            eligibility.write(stage / name, fields, data)
        (stage / f"build_summary_{day}.json").write_text(json.dumps(summary, indent=2) + "\n")
        shutil.copy(stage / f"eligible_stocks_{day}.csv", stage / "eligible_stocks.csv")  # latest
        for p in stage.iterdir():
            os.replace(p, outdir / p.name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="latest/ALL_STOCKS.csv")
    ap.add_argument("--ref", default="data/reference")
    ap.add_argument("--aliases", default="data/aliases.csv")
    ap.add_argument("--outdir", default="eligible")
    ap.add_argument("--date", default=datetime.now(IST).date().isoformat())
    a = ap.parse_args()
    ref = Path(a.ref)
    paths = {"nse": ref / "EQUITY_L.csv", "bse": ref / "Equity.csv"}
    pdfs = sorted(ref.glob("AverageMarketCapitalization*.pdf"))
    try:
        if not pdfs:
            raise ingest.SourceError(f"no AMFI PDF (AverageMarketCapitalization*.pdf) in {ref}")
        paths["amfi"] = pdfs[-1]
        for p in paths.values():
            if not p.exists():
                raise ingest.SourceError(f"missing reference file {p}")
        amfi = eligibility.read_amfi(paths["amfi"])
        summary = build(a.source, paths["nse"], paths["bse"], a.aliases, amfi, a.outdir, a.date)
    except (OSError, ingest.SourceError) as e:
        sys.exit(f"STOPPED: {e}")
    now = datetime.now(IST)
    summary["reference_files"] = {k: {"file": p.name, "age_days": file_age_days(p, now),
                                      "stale": file_age_days(p, now) > MAX_AGE_DAYS[k]} for k, p in paths.items()}
    Path(a.outdir, f"build_summary_{a.date}.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    for k, v in summary["reference_files"].items():
        if v["stale"]:
            print(f"WARNING: {v['file']} is {v['age_days']} days old; download a fresh copy", file=sys.stderr)


if __name__ == "__main__":
    main()
