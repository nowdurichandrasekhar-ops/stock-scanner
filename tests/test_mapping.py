import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from mapping import map_rows, tokens


def rec(isin, name):
    return {"isin": isin, "names": {name}, "company_name": name, "nse_symbol": "X"}


MASTER = {"INE1": rec("INE1", "Sun Pharmaceutical Industries Limited"),
          "INE2": rec("INE2", "Banco Products (I) Limited")}


def one(name, aliases=None, master=MASTER):
    return map_rows([{"row_number": 2, "name": name}], master, aliases)[0]


class MappingTests(unittest.TestCase):
    def test_normalised_exact(self):
        self.assertEqual(one("Banco Products (i) Ltd")["isin"], "INE2")
        self.assertEqual(tokens("A & B Ltd."), tokens("A and B Limited"))

    def test_abbreviation_is_never_auto_accepted(self):
        r = one("Sun Pharma.Inds.")
        self.assertEqual((r["mapping_status"], r["isin"]), ("review_suggested", ""))
        self.assertIn("INE1", r["candidates"])

    def test_two_companies_with_one_name_are_ambiguous(self):
        m = {"INE3": rec("INE3", "Acme Ltd"), "INE4": rec("INE4", "Acme Limited")}
        self.assertEqual(one("Acme", master=m)["mapping_status"], "review_ambiguous")

    def test_alias_and_unmatched(self):
        self.assertEqual(one("Sunny", {"Sunny": "INE1"})["mapping_status"], "matched")
        self.assertEqual(one("Sunny", {"Sunny": "BAD"})["mapping_status"], "review_alias_invalid")
        self.assertEqual(one("ICICINIFTY")["mapping_status"], "unmatched")


if __name__ == "__main__":
    unittest.main()
