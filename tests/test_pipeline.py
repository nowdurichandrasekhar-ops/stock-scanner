import sys, tempfile, unittest
from datetime import date, datetime, timedelta
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
import daily, nse_inbox, prices

IST = prices.IST
prices.PAUSE = 0


def epoch(d):
    return int(datetime(d.year, d.month, d.day, 0, 0, tzinfo=IST).timestamp())


def sessions(end, n):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


class FakeClient:
    def __init__(self, fail=None, extra=()):
        self.fail, self.extra, self.calls = fail, extra, 0

    def history(self, data):
        self.calls += 1
        sym = data["symbol"]
        if self.fail and self.fail in sym:
            return {"s": "error", "message": "boom"}
        a, b = date.fromisoformat(data["range_from"]), date.fromisoformat(data["range_to"])
        days = [d for d in sessions(date(2026, 12, 21), 900) if a <= d <= b] + list(self.extra)
        c = []
        for d in days:
            p = 100 + d.toordinal() * 0.01 % 50
            c.append([epoch(d), p, p + 1, p - 1, p + 0.5, 1000 + d.toordinal() % 97])
        return {"s": "ok", "candles": c}


def eligible(tmp, symbols=("AAA", "BBB")):
    p = Path(tmp, "eligible.csv")
    pd.DataFrame({"name": symbols, "nse_symbol": symbols}).to_csv(p, index=False)
    return p


NOW = datetime(2026, 12, 18, 19, 0, tzinfo=IST)  # Friday evening, after close


class PipelineTests(unittest.TestCase):
    def test_happy_path_and_idempotent_rerun(self):
        with tempfile.TemporaryDirectory() as t:
            args = (eligible(t), Path(t, "store"), Path(t, "inbox"), Path(t, "out"))
            s, out = daily.run(FakeClient(), *args, now=NOW)
            self.assertEqual(s["status"], "ok")
            self.assertEqual(s["latest_completed_session"], "2026-12-18")
            ind = out["technical_indicators.csv"]
            self.assertEqual(len(ind), 2)
            self.assertTrue(ind["sessions"].min() >= 250)
            c = FakeClient(); s2, out2 = daily.run(c, *args, now=NOW)
            self.assertEqual(len(out2["price_history.csv"]), len(out["price_history.csv"]))
            self.assertEqual(c.calls, 2)  # incremental: one short window per symbol

    def test_fetch_failure_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            s, out = daily.run(FakeClient(fail="BBB"), eligible(t), Path(t, "s"), Path(t, "i"), Path(t, "o"), now=NOW)
            self.assertEqual((s["status"], out), ("failed", None))
            self.assertEqual(s["failed_symbols"][0]["symbol"], "BBB")

    def test_incomplete_todays_candle_is_excluded(self):
        mid = datetime(2026, 12, 18, 11, 0, tzinfo=IST)
        df = pd.DataFrame([(date(2026, 12, 17), 1, 2, 1, 1.5, 9), (date(2026, 12, 18), 1, 2, 1, 1.5, 3)], columns=prices.COLS)
        good, issues = prices.clean(df, "X", prices.completed_cutoff(mid))
        self.assertEqual(list(good["date"]), [date(2026, 12, 17)])
        self.assertIn("incomplete_or_future_candle_excluded", [i["issue"] for i in issues])

    def test_validation_flags(self):
        d = sessions(date(2026, 12, 18), 8)
        rows = [(d[0], 10, 11, 9, 10, 5), (d[1], 10, 11, 9, 10, 0), (d[2], 10, 9, 9.5, 10, 5),  # bad high; zero volume above
                (d[3], 10, 11, 9, 10, 5), (d[3], 10, 11, 9, 10, 6), (d[4], 20, 21, 19, 20, 5)]
        _, issues = prices.clean(pd.DataFrame(rows, columns=prices.COLS), "X", date(2026, 12, 18))
        kinds = {i["issue"] for i in issues}
        self.assertTrue({"zero_volume", "invalid_ohlc_excluded", "duplicate_date",
                         "possible_corporate_action", "insufficient_history"} <= kinds)

    def test_changed_overlap_triggers_refetch(self):
        d = sessions(date(2026, 12, 18), 3)
        old = pd.DataFrame([(x, 100, 101, 99, 100, 5) for x in d], columns=prices.COLS)
        new = pd.DataFrame([(x, 50, 51, 49, 50, 10) for x in d], columns=prices.COLS)
        _, refetch = prices.merge_incremental(old, new)
        self.assertTrue(refetch)

    def test_inbox_filters_to_supplied_symbols_and_never_invents(self):
        with tempfile.TemporaryDirectory() as t:
            Path(t, "sec_bhavdata_full_18122026.csv").write_text(
                "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
                "AAA, EQ, 18-Dec-2026, 1, 1, 2, 1, 1, 150.5, 150, 1000, 15.0, 40, -, -\n"
                "ZZZ, EQ, 18-Dec-2026, 1, 1, 2, 1, 1, 9, 9, 10, 0.1, 1, 5, 50\n"
                "AAA, BE, 18-Dec-2026, 1, 1, 2, 1, 1, 9, 9, 10, 0.1, 1, 5, 50\n")
            df, files = nse_inbox.load_inbox(t, {"AAA"})
            self.assertEqual(len(df), 1)
            self.assertTrue(pd.isna(df["delivery_qty"].iloc[0]))
            Path(t, "sec_bhavdata_full_19122026.csv").write_text("SYMBOL,X\nAAA,1\n")
            with self.assertRaises(nse_inbox.InboxError):
                nse_inbox.load_inbox(t, {"AAA"})


if __name__ == "__main__":
    unittest.main()
