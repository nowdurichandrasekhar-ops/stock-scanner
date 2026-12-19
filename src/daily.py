"""Daily run: prices (Fyers) + delivery data (hand-downloaded NSE files) -> indicators."""
import argparse, json, os, sys
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd
import indicators, nse_inbox, prices

HISTORY_DAYS = 760  # about 500 trading sessions


def load_store(path):
    if not path.exists():
        return None
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def run(client, eligible_csv, store, inbox, outdir, now=None):
    now = now or datetime.now(prices.IST)
    cutoff = prices.completed_cutoff(now)
    elig = pd.read_csv(eligible_csv, dtype=str).fillna("")
    issues, failed, frames = [], [], {}
    store = Path(store); (store / "prices").mkdir(parents=True, exist_ok=True)
    for r in elig.itertuples():
        sym = r.nse_symbol
        if not sym:
            issues.append({"symbol": r.name, "date": None, "issue": "no_nse_symbol_skipped", "detail": ""})
            continue
        path = store / "prices" / f"{sym}.csv"
        old = load_store(path)
        full_start = cutoff - timedelta(days=HISTORY_DAYS)
        try:
            start = full_start if old is None else max(full_start, old["date"].max() - timedelta(days=7))
            new = prices.fetch_symbol(client, sym, start, cutoff)
            new, _ = prices.clean(new, sym, cutoff)
            merged, refetch = prices.merge_incremental(old, new)
            if refetch:
                issues.append({"symbol": sym, "date": None, "issue": "history_refetched",
                               "detail": "overlapping closes changed (possible adjustment)"})
                merged, _ = prices.clean(prices.fetch_symbol(client, sym, full_start, cutoff), sym, cutoff)
        except prices.FetchError as e:
            failed.append({"symbol": sym, "error": str(e)}); continue
        merged, found = prices.clean(merged, sym, cutoff)
        issues += found
        merged.to_csv(path, index=False)
        frames[sym] = merged
    status = {"status": "ok"}
    summary = {"run_at": now.isoformat(timespec="seconds"), "eligible_rows": len(elig),
               "price_source": "Fyers API v3 history (daily)", "failed_symbols": failed}
    if failed or not frames:
        summary["status"] = "failed"
        return summary, None
    issues += prices.missing_sessions(frames)
    latest = max(f["date"].max() for f in frames.values())
    nse, files = nse_inbox.load_inbox(inbox, set(frames))
    allp = pd.concat([f.assign(symbol=s) for s, f in frames.items()], ignore_index=True)
    issues += nse_inbox.cross_check(allp, nse)
    rows, stale = [], []
    for s, f in frames.items():
        f = f.merge(nse[nse["symbol"] == s][["date", "turnover_lacs", "delivery_qty", "delivery_pct"]],
                    on="date", how="left")
        f["turnover"] = f["turnover_lacs"] * 1e5
        row = indicators.snapshot(f, delivery=not nse.empty)
        d = f["delivery_pct"].dropna()
        row.update(symbol=s, latest_delivery_pct=float(d.iloc[-1]) if len(d) else None,
                   avg_delivery_pct_20=float(d.tail(20).mean()) if len(d) >= 20 else None)
        if row["date"] != latest:
            row["data_status"] = "stale_latest_candle"; stale.append(s)
            issues.append({"symbol": s, "date": row["date"], "issue": "stale_latest_candle", "detail": f"latest session {latest}"})
        elif row["sessions"] < prices.MIN_SESSIONS:
            row["data_status"] = "insufficient_history"
        else:
            row["data_status"] = "ok"
        rows.append(row)
    ind = pd.DataFrame(rows)
    ind.insert(0, "symbol", ind.pop("symbol"))
    bad = ind["data_status"] != "ok"
    summary.update(status="partial" if bad.any() else "ok", latest_completed_session=str(latest),
                   symbols=len(ind), symbols_not_ok=ind.loc[bad, "symbol"].tolist(),
                   nse_files_read=[Path(x).name for x in files],
                   delivery_data_dates=int(nse["date"].nunique()) if not nse.empty else 0,
                   issue_counts=pd.DataFrame(issues)["issue"].value_counts().to_dict() if issues else {})
    out = {"price_history.csv": allp.sort_values(["symbol", "date"]).assign(source="fyers"),
           "technical_indicators.csv": ind, "delivery_data.csv": nse,
           "data_issues.csv": pd.DataFrame(issues, columns=["symbol", "date", "issue", "detail"])}
    return summary, out


def publish(summary, out, outdir):
    outdir = Path(outdir); stage = outdir / ".staging"; stage.mkdir(parents=True, exist_ok=True)
    for name, df in out.items():
        df.to_csv(stage / name, index=False)
    (stage / "pipeline_summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    for p in stage.iterdir():
        os.replace(p, outdir / p.name)
    stage.rmdir()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eligible", default="eligible/eligible_stocks.csv")
    ap.add_argument("--store", default="store")
    ap.add_argument("--inbox", default="data/inbox")
    ap.add_argument("--outdir", default="output")
    a = ap.parse_args()
    from fyers_apiv3 import fyersModel
    from fyers_login import load_token
    client = fyersModel.FyersModel(client_id=os.environ["FYERS_APP_ID"], is_async=False,
                                   token=load_token(), log_path="")
    try:
        summary, out = run(client, a.eligible, a.store, a.inbox, a.outdir)
    except (OSError, nse_inbox.InboxError) as e:
        sys.exit(f"STOPPED: {e}")
    if out is None:
        Path(a.outdir).mkdir(exist_ok=True)
        Path(a.outdir, "last_failed_run.json").write_text(json.dumps(summary, indent=2) + "\n")
        sys.exit(f"STOPPED: price fetch failed for {len(summary['failed_symbols'])} symbols; previous outputs kept")
    publish(summary, out, a.outdir)
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
