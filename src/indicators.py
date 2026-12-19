"""Phase 5: technical indicators. Wilder smoothing for RSI/ATR; EMAs are seeded with
the simple average of their first n values. All functions return numpy arrays aligned
to the input, with NaN until enough history exists."""
import numpy as np
import pandas as pd


def sma(x, n):
    return pd.Series(x, dtype=float).rolling(n).mean().to_numpy()


def ema(x, n):
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), np.nan)
    valid = np.flatnonzero(~np.isnan(x))
    if len(valid) < n:
        return out
    s = valid[0] + n - 1
    out[s] = x[valid[0]:s + 1].mean()
    k = 2.0 / (n + 1)
    for i in range(s + 1, len(x)):
        out[i] = x[i] * k + out[i - 1] * (1 - k)
    return out


def wilder(x, n):
    """Wilder's smoothing, seeded with the mean of the first n valid values."""
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), np.nan)
    valid = np.flatnonzero(~np.isnan(x))
    if len(valid) < n:
        return out
    s = valid[0] + n - 1
    out[s] = x[valid[0]:s + 1].mean()
    for i in range(s + 1, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def rsi(close, n=14):
    d = np.diff(np.asarray(close, dtype=float), prepend=np.nan)
    ag, al = wilder(np.where(d > 0, d, 0.0) + 0 * d, n), wilder(np.where(d < 0, -d, 0.0) + 0 * d, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(al == 0, 100.0, 100.0 - 100.0 / (1.0 + ag / al))
    return np.where(np.isnan(ag), np.nan, out)


def true_range(high, low, close):
    h, l, c = (np.asarray(v, dtype=float) for v in (high, low, close))
    pc = np.concatenate([[np.nan], c[:-1]])
    return np.fmax(np.fmax(h - l, np.abs(h - pc)), np.abs(l - pc))


def atr(high, low, close, n=14):
    return wilder(true_range(high, low, close), n)


def macd(close, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def snapshot(df, delivery=None):
    """Indicator row for the latest session of one symbol (df sorted by date)."""
    c, h, l, v = (df[k].to_numpy(float) for k in ("close", "high", "low", "volume"))
    m, ms, mh = macd(c)
    value = c * v  # close x volume, used unless exchange turnover covers the window
    basis = "close_x_volume_approx"
    if delivery is not None and "turnover" in df:
        t = df["turnover"].to_numpy(float)
        if len(t) >= 20 and not np.isnan(t[-20:]).any():
            value, basis = t, "nse_turnover"
    n = len(df)
    hi52 = h[-252:].max() if n >= 252 else np.nan
    lo52 = l[-252:].min() if n >= 252 else np.nan
    res = h[-21:-1].max() if n >= 21 else np.nan
    sup = l[-21:-1].min() if n >= 21 else np.nan
    last = lambda a: float(a[-1])
    avg20 = last(sma(v, 20))
    row = {
        "date": df["date"].iloc[-1], "sessions": n, "close": last(c),
        **{f"ema{k}": last(ema(c, k)) for k in (20, 50, 200)},
        **{f"sma{k}": last(sma(c, k)) for k in (5, 10, 20, 50, 200)},
        "rsi14": last(rsi(c)), "macd": last(m), "macd_signal": last(ms), "macd_hist": last(mh),
        "atr14": last(atr(h, l, c)),
        "avg_volume_20": avg20, "avg_volume_50": last(sma(v, 50)),
        "volume_vs_avg20": float(v[-1] / avg20) if avg20 else np.nan,
        "avg_traded_value_20_cr": last(sma(value, 20)) / 1e7,
        "traded_value_basis": basis,
        "high_52w": hi52, "low_52w": lo52,
        "pct_from_52w_high": (c[-1] / hi52 - 1) * 100 if hi52 == hi52 else np.nan,
        "resistance_20d": res, "support_20d": sup,
        "breakout_above_resistance": bool(c[-1] > res) if res == res else None,
    }
    return row
