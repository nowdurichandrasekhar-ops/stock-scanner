"""Phase 4b: read NSE sec_bhavdata_full_*.csv files that the person downloaded by hand
into data/inbox/, keep only the supplied symbols, and store delivery data."""
import glob
import pandas as pd

NEEDED = ["SYMBOL", "SERIES", "DATE1", "CLOSE_PRICE", "AVG_PRICE", "TTL_TRD_QNTY",
          "TURNOVER_LACS", "NO_OF_TRADES", "DELIV_QTY", "DELIV_PER"]
RENAME = {"CLOSE_PRICE": "nse_close", "AVG_PRICE": "nse_avg_price", "TTL_TRD_QNTY": "nse_volume",
          "TURNOVER_LACS": "turnover_lacs", "NO_OF_TRADES": "trades",
          "DELIV_QTY": "delivery_qty", "DELIV_PER": "delivery_pct"}


class InboxError(Exception):
    pass


def read_file(path, symbols):
    df = pd.read_csv(path, skipinitialspace=True, dtype=str)
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in NEEDED if c not in df.columns]
    if missing:
        raise InboxError(f"{path}: missing columns {missing}; found {list(df.columns)}")
    df = df.apply(lambda s: s.str.strip())
    df = df[(df["SERIES"] == "EQ") & df["SYMBOL"].isin(symbols)]
    df["date"] = pd.to_datetime(df["DATE1"], format="%d-%b-%Y", errors="coerce").dt.date
    if df["date"].isna().any():
        raise InboxError(f"{path}: unreadable DATE1 values")
    for src, dst in RENAME.items():
        df[dst] = pd.to_numeric(df[src], errors="coerce")  # '-' becomes NaN, never a guessed number
    df["source_file"] = str(path).split("/")[-1]
    return df.rename(columns={"SYMBOL": "symbol"})[["symbol", "date", *RENAME.values(), "source_file"]]


def load_inbox(folder, symbols):
    files = sorted(glob.glob(f"{folder}/sec_bhavdata_full_*.csv"))
    frames = [read_file(f, symbols) for f in files]
    if not frames:
        return pd.DataFrame(columns=["symbol", "date", *RENAME.values(), "source_file"]), files
    out = pd.concat(frames).sort_values(["symbol", "date"])
    return out.drop_duplicates(["symbol", "date"], keep="last").reset_index(drop=True), files


def cross_check(prices, nse, tol=0.005):
    """Dates where Fyers' close and NSE's close differ by more than tol."""
    m = prices.merge(nse, on=["symbol", "date"])
    bad = m[(m["close"] - m["nse_close"]).abs() / m["nse_close"] > tol]
    return [{"symbol": r.symbol, "date": r.date, "issue": "fyers_vs_nse_close_mismatch",
             "detail": f"fyers {r.close} vs nse {r.nse_close}"} for r in bad.itertuples()]
