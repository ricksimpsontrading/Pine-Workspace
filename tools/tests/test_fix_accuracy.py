# SPDX-License-Identifier: Apache-2.0
"""Accuracy of the conclusions: an unannounced change of drawing objects is never covered by a
"none" verdict (recommend.py), and the static impact analysis never says "stays identical" for an
output it cannot follow (impact.py): values, chart placement and untracked capabilities are told apart.
No engine call."""
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.pws_workspace import impact, qualify, recommend
from tools.tests.test_adaptive_loop import make_run


class UnannouncedObjects(unittest.TestCase):
    """ADE-02: values changed as predicted and a drawing object changed without being announced."""
    def test_next_reviews_the_objects(self):
        tmp = Path(tempfile.mkdtemp(prefix="pws objects ")); self.addCleanup(shutil.rmtree, tmp, True)
        l1 = [{"id": 1, "x1": 5, "y1": 100.0, "x2": 10, "y2": 101.0, "xloc": "bi"}]
        l2 = [{"id": 1, "x1": 5, "y1": 100.0, "x2": 10, "y2": 150.0, "xloc": "bi"}]
        a = make_run(tmp / "a", "pexec-a", drawings={"lines": l1}, src="//@version=6\nA\n")
        b = make_run(tmp / "b", "pexec-b", vals=[50.0 + i * 0.6 for i in range(30)], drawings={"lines": l2}, src="//@version=6\nB\n")
        fake = lambda cmd: {"comparable": True, "status": "PINETS_REGRESSION_CHANGED", "changed": [{"plot": "RSI", "first_divergence_index": 1}]}
        q = qualify.qualify(Path("."), b, a, runner=fake)
        exp = {"change": ["values"], "unchanged": ["styles"], "may_change": ["values"],
               "declared_by_holder": {"change": ["values"], "unchanged": []},
               "outputs": {"RSI": {"status": "may-change", "facet": "values"}, "Upper": {"status": "stays-identical", "facet": "values"}},
               "impact": []}
        st = {"result": {"run_id": "pexec-b", "revision_sha256": "B", "state": "ok", "run_dir": str(b)}}
        out = recommend._for_result(st, {"result": {"run_id": "pexec-b"}, "qualification": q}, exp, root=Path("."))
        self.assertEqual(out["facts"]["observed_not_declared"], ["objects"])
        self.assertEqual(out["next_check"]["kind"], "review-objects")
        self.assertIn("nor announced by the impact analysis", out["next_check"]["reason"])


def _row(an, name):
    return next(r for r in an["outputs"] if r.get("output") == name)


class StaticImpactCases(unittest.TestCase):
    """ADE-01: the six cases where the analysis said "stays-identical" for an output that can change."""
    def assertNotIdentical(self, an, name, kind):
        r = _row(an, name)
        self.assertNotEqual(r["status"], "stays-identical", r)
        self.assertEqual(r.get("change_kind"), kind, r)
        return r

    def test_strategy_equity_is_not_followed(self):
        old = ("//@version=6\nstrategy('s')\nf = ta.sma(close, 10)\ns = ta.sma(close, 20)\n"
               "if ta.crossover(f, s)\n    strategy.entry('L', strategy.long)\nplot(strategy.equity, title='Equity')\n")
        new = old.replace("ta.sma(close, 10)", "ta.sma(close, 12)")
        r = self.assertNotIdentical(impact.analyse(old, new), "Equity", "not-followed")
        self.assertEqual(r["status"], "uncertain")

    def test_all_collection_is_not_followed(self):
        old = ("//@version=6\nindicator('l', overlay=true)\nif close > open\n    label.new(bar_index, high, 'u')\n"
               "plot(array.size(label.all), title='Labels')\n")
        new = old.replace("close > open", "close > open * 1.01")
        self.assertNotIdentical(impact.analyse(old, new), "Labels", "not-followed")

    def test_reordered_statements_change_values(self):
        old = "//@version=6\nindicator('r')\nvar float a = 0.0\na := close\nb = a\nplot(b, title='B')\n"
        new = "//@version=6\nindicator('r')\nvar float a = 0.0\nb = a\na := close\nplot(b, title='B')\n"
        r = self.assertNotIdentical(impact.analyse(old, new), "B", "values")
        self.assertEqual(r["status"], "may-change")

    def test_declaration_timeframe_makes_values_uncertain(self):
        old = "//@version=6\nindicator('t')\nx = ta.sma(close, 5)\nplot(x, title='X')\n"
        new = old.replace("indicator('t')", "indicator('t', timeframe = 'D')")
        an = impact.analyse(old, new)
        self.assertTrue(an["declaration_changed"])
        self.assertNotIdentical(an, "X", "values")

    def test_every_ohlc_argument_of_plotcandle_is_followed(self):
        old = "//@version=6\nindicator('c')\nh = high\nplotcandle(open, h, low, close, title='C')\n"
        new = old.replace("h = high", "h = high * 2")
        r = self.assertNotIdentical(impact.analyse(old, new), "C", "values")
        self.assertEqual(r["status"], "may-change")

    def test_offset_is_chart_placement_not_style(self):
        old = "//@version=6\nindicator('o')\nplot(close, title='P', offset=0)\n"
        new = old.replace("offset=0", "offset=3")
        r = self.assertNotIdentical(impact.analyse(old, new), "P", "placement")
        self.assertEqual(r["status"], "may-change")

    def test_cases_already_explained_stay_as_they_are(self):
        old = "//@version=6\nindicator('k')\nplot(ta.rsi(close, 14), title='RSI')\nhline(70, 'Upper')\nhline(30, 'Lower')\n"
        new = old.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
        an = impact.analyse(old, new)
        self.assertEqual(_row(an, "RSI")["status"], "may-change")
        self.assertEqual(_row(an, "Upper")["status"], "stays-identical")
        self.assertEqual(_row(an, "Lower")["status"], "stays-identical")
        style = old.replace("plot(ta.rsi(close, 14), title='RSI')", "plot(ta.rsi(close, 14), title='RSI', color=color.red)")
        self.assertEqual(_row(impact.analyse(old, style), "RSI")["status"], "stays-identical")


if __name__ == "__main__":
    unittest.main()
