import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from ingest import SourceError, parse, run


class IngestTests(unittest.TestCase):
    def test_reads_column_b_and_keeps_exact_name(self):
        rows = parse(b'symbol,name,x\nZZZ," Acme Ltd ",1\n')
        self.assertEqual(rows, [{"row_number": 2, "name": " Acme Ltd ", "ingest_status": "ok"}])

    def test_column_a_has_no_effect(self):
        self.assertEqual(parse(b"symbol,name\nA,Acme\n"), parse(b"symbol,name\nB,Acme\n"))

    def test_missing_and_duplicates_are_kept(self):
        rows = parse(b"s,name\n1,\n2,Acme Ltd\n3,Acme Ltd\n4,Beta Ltd.\n5,BETA LTD\n")
        self.assertEqual([r["ingest_status"] for r in rows],
                         ["missing_name", "duplicate_exact", "duplicate_exact",
                          "duplicate_normalised", "duplicate_normalised"])

    def test_malformed_sources_stop(self):
        for bad in (b"", b"symbol,title\nA,B\n", b"s,name\n", b"s,name\nonly\n",
                    b's,name\n1,"open\n', b"s,name\n1,\xff\n"):
            with self.subTest(bad=bad), self.assertRaises(SourceError):
                parse(bad)

    def test_failed_run_preserves_previous_output(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d, "in.csv"), Path(d, "out")
            src.write_bytes(b"s,name\n1,Acme\n")
            run(src, out)
            before = (out / "ingested_names.csv").read_bytes()
            src.write_bytes(b"bad\n")
            with self.assertRaises(SourceError):
                run(src, out)
            self.assertEqual(before, (out / "ingested_names.csv").read_bytes())


if __name__ == "__main__":
    unittest.main()
