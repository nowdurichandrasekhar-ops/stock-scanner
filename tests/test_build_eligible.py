import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
import build_eligible, ingest

AMFI = [{"rank": 1, "name": "Big Ltd", "isin": "INE000A01011", "nse_symbol": "BIG", "category": "Large Cap"},
        {"rank": 300, "name": "Tiny Ltd", "isin": "INE000B01011", "nse_symbol": "TINY", "category": "Small Cap"}]


def fixtures(t, names):
    t = Path(t)
    (t / "src.csv").write_text("symbol,name\n" + "".join(f"Z{i},{n}\n" for i, n in enumerate(names)))
    (t / "nse.csv").write_text("SYMBOL,NAME OF COMPANY,SERIES,DATE OF LISTING,PAID UP VALUE,MARKET LOT,ISIN NUMBER,FACE VALUE\n"
                               "BIG,Big Limited,EQ,x,1,1,INE000A01011,1\nTINY,Tiny Limited,EQ,x,1,1,INE000B01011,1\n")
    (t / "bse.csv").write_text("Security Code,Issuer Name,Security Id,Security Name,Status,Group,Face Value,ISIN No,Instrument\n"
                               "1,Other Limited,OTH,Other Ltd,Active,A,1,INE999Z01011,Equity\n")
    return t


class BuildTests(unittest.TestCase):
    def test_builds_dated_and_latest_files_with_every_row_accounted(self):
        with tempfile.TemporaryDirectory() as t:
            f = fixtures(t, ["Big Ltd", "Tiny Ltd", "Nowhere Ltd", "Some ETF"])
            s = build_eligible.build(f / "src.csv", f / "nse.csv", f / "bse.csv", None, AMFI, f / "out", "2026-12-21")
            self.assertEqual((s["eligible"], s["excluded"]), (1, 3))
            self.assertEqual(s["exclusion_reasons"],
                             {"not_ordinary_equity": 1, "small_cap": 1, "unmatched_excluded_by_user": 1})
            out = f / "out"
            self.assertTrue((out / "eligible_stocks_2026-12-21.csv").exists())
            self.assertEqual((out / "eligible_stocks.csv").read_text(),
                             (out / "eligible_stocks_2026-12-21.csv").read_text())
            self.assertEqual(json.loads((out / "build_summary_2026-12-21.json").read_text())["eligible"], 1)

    def test_nothing_published_when_no_stock_is_eligible(self):
        with tempfile.TemporaryDirectory() as t:
            f = fixtures(t, ["Tiny Ltd"])
            with self.assertRaises(ingest.SourceError):
                build_eligible.build(f / "src.csv", f / "nse.csv", f / "bse.csv", None, AMFI, f / "out", "2026-12-21")
            self.assertFalse((f / "out").exists() and any((f / "out").iterdir()))

    def test_bad_source_stops_before_writing(self):
        with tempfile.TemporaryDirectory() as t:
            f = fixtures(t, ["Big Ltd"])
            (f / "src.csv").write_text("symbol,title\nA,B\n")
            with self.assertRaises(ingest.SourceError):
                build_eligible.build(f / "src.csv", f / "nse.csv", f / "bse.csv", None, AMFI, f / "out", "2026-12-21")


if __name__ == "__main__":
    unittest.main()
