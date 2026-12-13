"""Phase 2: map ingested names to NSE/BSE listings. Only exact (normalised) or
reviewed-alias matches are accepted; abbreviations are suggestions for review."""
import argparse, collections, csv, os, re, sys
from pathlib import Path
from ingest import SourceError, parse

FIELDS = ["row_number", "name", "mapping_status", "method", "company_name", "isin",
          "nse_symbol", "nse_series", "bse_code", "bse_group", "listing_status", "candidates"]


def tokens(name):
    s = name.casefold().replace("&", " and ")
    s = re.sub(r"\(\s*i\s*\)?", " india ", s)
    s = s.replace("'", "")
    t = re.findall(r"[a-z0-9]+", s)
    while t and t[-1] in ("limited", "ltd"):
        t.pop()
    if t[:1] == ["the"]:
        t = t[1:]
    return tuple(t)


def read(path, required):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise SourceError(f"{path}: {e}")
    rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in rows]
    if not rows or not set(required) <= set(rows[0]):
        raise SourceError(f"{path}: missing columns {required}")
    return rows


def load_master(nse_path, bse_path):
    master = {}  # ISIN -> record

    def add(isin, names, **data):
        r = master.setdefault(isin, {"isin": isin, "names": set()})
        r["names"].update(n for n in names if n)
        r.update(data)

    for r in read(nse_path, ["SYMBOL", "NAME OF COMPANY", "SERIES", "ISIN NUMBER"]):
        add(r["ISIN NUMBER"], [r["NAME OF COMPANY"]], company_name=r["NAME OF COMPANY"],
            nse_symbol=r["SYMBOL"], nse_series=r["SERIES"])
    for r in read(bse_path, ["Security Code", "Issuer Name", "Security Name", "Status",
                             "Group", "ISIN No", "Instrument"]):
        if r["Instrument"] != "Equity" or not r["ISIN No"].startswith("INE"):
            continue
        add(r["ISIN No"], [r["Issuer Name"], r["Security Name"]],
            bse_code=r["Security Code"], bse_group=r["Group"], bse_status=r["Status"])
        master[r["ISIN No"]].setdefault("company_name", r["Issuer Name"])
    return master


def abbreviates(short, full):
    """True if each short token abbreviates the matching full token."""
    def one(a, b):
        it = iter(b)
        return a[0] == b[0] and all(c in it for c in a)
    if len(short) > len(full) or not short:
        return False
    if len("".join(short)) >= 3 and "".join(full).startswith("".join(short)):
        return True
    return len("".join(short)) >= 5 and all(map(one, short, full))


def match(name, master, index, aliases):
    if name in aliases:
        isin = aliases[name]
        if isin not in master:
            return "review_alias_invalid", "alias", []
        return "matched", "reviewed_alias", [isin]
    key = tokens(name)
    hits = sorted(index.get(key, ()))
    if hits:
        return ("matched" if len(hits) == 1 else "review_ambiguous"), "exact_name", hits
    hits = sorted({i for k, isins in index.items() if abbreviates(key, k) for i in isins})
    if hits:
        return "review_suggested", "abbreviation", hits
    return "unmatched", "", []


def map_rows(rows, master, aliases=None):
    index = collections.defaultdict(set)
    for isin, r in master.items():
        for n in r["names"]:
            index[tokens(n)].add(isin)
    out = []
    for row in rows:
        status, method, hits = match(row["name"], master, index, aliases or {})
        rec = dict.fromkeys(FIELDS, "")
        rec.update(row_number=row["row_number"], name=row["name"],
                   mapping_status=status, method=method)
        if status == "matched":
            m = master[hits[0]]
            rec.update({k: m.get(k, "") for k in FIELDS if k in m})
            listed = [x for x, k in (("NSE", "nse_symbol"), ("BSE", "bse_code")) if m.get(k)]
            rec["listing_status"] = "listed:" + "+".join(listed)
        else:
            rec["candidates"] = " | ".join(
                f"{master[i]['company_name']} [{i}]" for i in hits[:5])
            if len(hits) > 5:
                rec["candidates"] += f" | +{len(hits) - 5} more"
        out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="latest/ALL_STOCKS.csv")
    ap.add_argument("--nse", default="data/reference/EQUITY_L.csv")
    ap.add_argument("--bse", default="data/reference/Equity.csv")
    ap.add_argument("--aliases", default="data/aliases.csv", help="columns: name,isin")
    ap.add_argument("--outdir", default="output")
    a = ap.parse_args()
    try:
        rows = parse(Path(a.input).read_bytes())
        aliases = {}
        if os.path.exists(a.aliases):
            aliases = {r["name"]: r["isin"] for r in read(a.aliases, ["name", "isin"])}
        out = map_rows(rows, load_master(a.nse, a.bse), aliases)
    except (OSError, SourceError) as e:
        sys.exit(f"STOPPED: {e}")
    outdir = Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    tmp = outdir / "mapping_audit.csv.tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(out)
    os.replace(tmp, outdir / "mapping_audit.csv")
    print(dict(collections.Counter(r["mapping_status"] for r in out)))


if __name__ == "__main__":
    main()
