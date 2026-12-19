import json, sys, tempfile, unittest
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
import run_eligibility as r
from ingest import SourceError


class ManifestTests(unittest.TestCase):
    def manifest(self, d, **kw):
        m = {"nse_equity_list": "2026-12-12", "bse_equity_list": "2026-12-12", "amfi_period_end": "2026-06-30"}
        m.update(kw)
        Path(d, "MANIFEST.json").write_text(json.dumps(m))

    def test_fresh_manifest_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.manifest(d); r.check_manifest(Path(d, "MANIFEST.json"), date(2026, 12, 19))

    def test_stale_or_missing_reference_stops(self):
        with tempfile.TemporaryDirectory() as d:
            self.manifest(d)
            with self.assertRaises(SourceError):
                r.check_manifest(Path(d, "MANIFEST.json"), date(2027, 2, 1))   # NSE/BSE list too old
            self.manifest(d, nse_equity_list="2027-01-20", bse_equity_list="2027-01-20")
            with self.assertRaises(SourceError):
                r.check_manifest(Path(d, "MANIFEST.json"), date(2027, 1, 21))  # AMFI Jan-Jun list superseded
            with self.assertRaises(SourceError):
                r.check_manifest(Path(d, "nope.json"), date(2026, 12, 19))


if __name__ == "__main__":
    unittest.main()
