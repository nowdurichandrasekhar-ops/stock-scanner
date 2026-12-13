import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from eligibility import decide, validate
from ingest import SourceError

AMFI = [{"rank": 1, "name": "Big Ltd", "isin": "INE1", "nse_symbol": "BIG", "category": "Large Cap"},
        {"rank": 300, "name": "Tiny Ltd", "isin": "INE2", "nse_symbol": "TINY", "category": "Small Cap"}]


def row(**kw):
    base = dict(name="x", mapping_status="matched", isin="INE1", nse_symbol="", company_name="x",
                nse_series="EQ", bse_group="A")
    return {**base, **kw}


class EligibilityTests(unittest.TestCase):
    def test_reasons(self):
        cases = [(row(), ""), (row(isin="INE2"), "small_cap"),
                 (row(isin="INE9"), "not_in_amfi_large_or_mid"),
                 (row(isin="INE9", nse_symbol="BIG"), "review_isin_mismatch"),
                 (row(mapping_status="unmatched"), "unmatched_excluded_by_user"),
                 (row(name="Some ETF"), "not_ordinary_equity"),
                 (row(nse_series="BE"), "restricted_trading_segment")]
        for r, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(decide(r, AMFI)[1], reason)

    def test_incomplete_amfi_file_stops(self):
        with self.assertRaises(SourceError):
            validate(AMFI)


if __name__ == "__main__":
    unittest.main()
