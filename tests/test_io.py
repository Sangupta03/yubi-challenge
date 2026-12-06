import contextlib
import io
import json
import re
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tests.helpers import small_market, warm_engine
from fairband.cli import _csv_safe, main
from fairband.data import load_market, save_market
from fairband.report import render


def append(path: Path, line: str):
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


class InputValidation(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        save_market(small_market()[0], self.dir)

    def test_round_trip(self):
        m = load_market(self.dir)
        self.assertEqual(len(m.bonds), len(small_market()[0].bonds))
        self.assertEqual(len(m.trades), len(small_market()[0].trades))
        self.assertEqual(m.rejected, [])

    def test_garbage_rows_are_quarantined(self):
        day = small_market()[0].curve_dates()[-1].isoformat()
        bad = [f"{day},NOPE,100,1", f"{day},BND0000,nan,1", f"{day},BND0000,inf,1",
               f"{day},BND0000,100,-5", "not-a-date,BND0000,100,1", "1999-01-01,BND0000,100,1",
               f"{day},BND0000", f"{day},BND0000,1000000,1"]
        for line in bad:
            append(self.dir / "trades.csv", line)
        append(self.dir / "bonds.csv", "BND0000,X,BANK,A,0.08,2,30/360,2030-01-01,1,0")
        m = load_market(self.dir)
        self.assertEqual(len(m.rejected), len(bad) + 1)
        self.assertEqual(len(m.trades), len(small_market()[0].trades))

    def test_cli_value_and_clean_errors(self):
        out = self.dir / "out"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["value", "--data", str(self.dir), "--out", str(out)]), 0)
            self.assertEqual(main(["value", "--data", str(self.dir / "missing")]), 2)
            self.assertEqual(main(["value", "--data", str(self.dir), "--bond", "ZZZ"]), 2)
        self.assertTrue((out / "report.html").exists())
        self.assertTrue((out / "valuations.csv").exists())


class OutputSafety(unittest.TestCase):
    def test_hostile_identifier_cannot_break_out_of_the_report(self):
        engine = warm_engine()
        base = next(iter(engine.market.bonds.values()))
        evil = "</script><script>alert(1)</script>"
        bond = replace(base, bond_id=evil)
        value = engine.value(bond)
        page = render([value], {evil: bond}, {"asof": "x", "level": 90, "source": "x", "tiles": []})
        self.assertNotIn(evil, page)
        data = re.search(r'id="data">(.*?)</script>', page, re.S).group(1)
        self.assertEqual(json.loads(data)["rows"][0]["bond_id"], evil)

    def test_csv_formula_injection_neutralised(self):
        self.assertEqual(_csv_safe("=HYPERLINK(1)"), "'=HYPERLINK(1)")


if __name__ == "__main__":
    unittest.main()
