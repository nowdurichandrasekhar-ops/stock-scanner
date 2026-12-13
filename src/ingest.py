"""Phase 1: ingest candidate names from column B ("name") only, and audit them."""
import argparse, collections, csv, hashlib, io, json, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NAME_COL = 1  # column B; no other data column is ever read


class SourceError(Exception):
    pass


def normalise(name):
    return " ".join(re.sub(r"[^\w&]+", " ", name.casefold()).split())


def parse(raw: bytes):
    try:
        text = raw.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as e:
        raise SourceError(f"unreadable CSV: {e}")
    if not rows or len(rows[0]) <= NAME_COL or rows[0][NAME_COL] != "name":
        raise SourceError('column B header must be exactly "name"')
    width = len(rows[0])
    out = []
    # row_number is the CSV record number; the header is record 1
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != width:
            raise SourceError(f"record {number}: expected {width} fields, got {len(row)}")
        out.append({"row_number": number, "name": row[NAME_COL]})
    if not out:
        raise SourceError("no data rows")
    exact = collections.Counter(r["name"] for r in out if r["name"].strip())
    norm = collections.Counter(normalise(r["name"]) for r in out if r["name"].strip())
    for r in out:
        if not r["name"].strip():
            status = "missing_name"
        elif exact[r["name"]] > 1:
            status = "duplicate_exact"
        elif norm[normalise(r["name"])] > 1:
            status = "duplicate_normalised"
        else:
            status = "ok"
        r["ingest_status"] = status
    return out


def git_commit(path: Path):
    """HEAD SHA, only if the file is tracked and unmodified."""
    def git(*args):
        return subprocess.run(["git", "-C", str(path.resolve().parent), *args],
                              capture_output=True, text=True, check=True).stdout.strip()
    try:
        git("ls-files", "--error-unmatch", path.name)
        if git("status", "--porcelain", "--", path.name):
            return None
        return git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        return None


def run(source, outdir, commit=None, session_date=None):
    source, outdir = Path(source), Path(outdir)
    try:
        raw = source.read_bytes()
    except OSError as e:
        raise SourceError(f"source unavailable: {e}")
    rows = parse(raw)  # validate everything before touching outputs
    audit = {
        "source_file": source.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "git_commit_sha": commit or git_commit(source),
        "retrieved_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds"),
        "session_date": session_date,
        "data_rows": len(rows),
        "status_counts": dict(collections.Counter(r["ingest_status"] for r in rows)),
    }
    outdir.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["row_number", "name", "ingest_status"], lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    files = {"ingested_names.csv": buf.getvalue(),
             "source_audit.json": json.dumps(audit, indent=2) + "\n"}
    for name, body in files.items():
        (outdir / f"{name}.tmp").write_text(body, encoding="utf-8")
    for name in files:
        os.replace(outdir / f"{name}.tmp", outdir / name)
    return rows, audit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="latest/ALL_STOCKS.csv")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--commit")
    ap.add_argument("--session-date")
    a = ap.parse_args()
    try:
        _, audit = run(a.input, a.outdir, a.commit, a.session_date)
    except SourceError as e:
        sys.exit(f"STOPPED: {e}")
    print(json.dumps(audit, indent=2))


if __name__ == "__main__":
    main()
