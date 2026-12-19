"""Phase 4a: daily candles from the Fyers history API, with validation.
Fyers is the price source (documented broker API); NSE bhavcopy is used as a
cross-check where the person has supplied it."""
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
COLS = ["date", "open", "high", "low", "close", "volume"]
MIN_SESSIONS = 250
CLOSE_BUFFER_HOUR, CLOSE_BUFFER_MIN = 16, 30  # today's candle is used only after this IST time


class FetchError(Exception):
    pass


def fyers_symbol(nse_symbol):
    return f"NSE:{nse_symbol}-EQ"


def completed_cutoff(now=None):
    """Latest date a candle may carry: today only after the close buffer, else yesterday."""
    now = now or datetime.now(IST)
    after = (now.hour, now.minute) >= (CLOSE_BUFFER_HOUR, CLOSE_BUFFER_MIN)
    return now.date() if after else now.date() - timedelta(days=1)


def windows(start: date, end: date, span=360):
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=span - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


PAUSE = 1.2  # seconds between requests, to stay inside Fyers rate limits


def fetch_symbol(client, nse_symbol, start, end, pause=None):
    rows = []
    for a, b in windows(start, end):
        resp = client.history(data={"symbol": fyers_symbol(nse_symbol), "resolution": "D",
                                    "date_format": "1", "range_from": a.isoformat(),
                                    "range_to": b.isoformat(), "cont_flag": "1"})
        if resp.get("s") != "ok":
            raise FetchError(f"{nse_symbol}: {resp.get('message', resp)}")
        for t, o, h, l, c, v in resp.get("candles", []):
            rows.append((datetime.fromtimestamp(t, IST).date(), o, h, l, c, v))
        time.sleep(PAUSE if pause is None else pause)
    return pd.DataFrame(rows, columns=COLS)


def clean(df, symbol, cutoff):
    """Return (good rows, issues). Rows that fail checks are reported, never silently dropped."""
    issues = []
    add = lambda d, kind, detail="": issues.append(
        {"symbol": symbol, "date": d, "issue": kind, "detail": detail})
    df = df.copy()
    future = df["date"] > cutoff
    for d in df.loc[future, "date"]:
        add(d, "incomplete_or_future_candle_excluded")
    df = df[~future]
    for d in df.loc[df["date"].duplicated(keep=False), "date"].unique():
        add(d, "duplicate_date", "kept last")
    df = df.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    bad = ((df[["open", "high", "low", "close"]] <= 0).any(axis=1) | (df["high"] < df[["open", "close", "low"]].max(axis=1))
           | (df["low"] > df[["open", "close", "high"]].min(axis=1)) | df[COLS[1:]].isna().any(axis=1))
    for d in df.loc[bad, "date"]:
        add(d, "invalid_ohlc_excluded")
    df = df[~bad].reset_index(drop=True)
    for d in df.loc[df["volume"] <= 0, "date"]:
        add(d, "zero_volume")
    chg = df["close"].pct_change().abs()
    for d, x in zip(df.loc[chg > 0.20, "date"], chg[chg > 0.20]):
        add(d, "possible_corporate_action", f"close moved {x:.0%} in one session")
    flat = (df["close"].diff() == 0).astype(int)
    run = flat.groupby((flat == 0).cumsum()).cumsum()
    for d in df.loc[run == 5, "date"]:
        add(d, "stale_price", "close unchanged for 5 sessions")
    if len(df) < MIN_SESSIONS:
        add(df["date"].iloc[-1] if len(df) else None, "insufficient_history", f"{len(df)} sessions")
    return df, issues


def missing_sessions(frames):
    """Dates present for at least half the symbols but absent for some symbol."""
    allv = pd.concat([f.assign(symbol=s) for s, f in frames.items()])
    counts = allv.groupby("date")["symbol"].nunique()
    calendar = set(counts[counts >= len(frames) / 2].index)
    out = []
    for s, f in frames.items():
        lo = f["date"].min() if len(f) else None
        have = set(f["date"])
        out += [{"symbol": s, "date": d, "issue": "missing_session", "detail": "present for most symbols"}
                for d in sorted(calendar - have) if lo and d >= lo]
    return out


def merge_incremental(old, new, tol=0.005):
    """Merge new candles into stored history. If overlapping closes disagree (e.g. an
    adjustment after a split), return refetch=True so the caller replaces the history."""
    if old is None or old.empty:
        return new, False
    ov = old.merge(new, on="date", suffixes=("_o", "_n"))
    if len(ov) and ((ov["close_o"] - ov["close_n"]).abs() / ov["close_o"] > tol).any():
        return new, True
    keep = old[~old["date"].isin(new["date"])]
    return pd.concat([keep, new]).sort_values("date").reset_index(drop=True), False
