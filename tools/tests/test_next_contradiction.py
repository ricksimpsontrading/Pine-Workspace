# SPDX-License-Identifier: Apache-2.0
"""local-test next when the holder's explicit expectation and the impact prediction are recorded for the same
revision: an output whose facet the holder declared unchanged and that differs is named with its first useful
check, the prediction kept beside it to explain the gap; the previous answers stay when there is no holder
declaration, when the proof is missing, when the runs are not comparable, and for records made before."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import live, local_test, qualify, recommend
from tools.tests.test_adaptive_loop import make_run, rewrite_run
from tools.tests.test_impact import BASE
from tools.tests.test_next_check import REAL_COMPARE, ROOT

SRC = BASE.replace('"Overbought"', '"Sig"')
NEW = SRC.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
REF_VALS = [None] * 9 + [40.0 + i for i in range(21)]
RES_VALS = [None] * 19 + [60.0 + i for i in range(11)]


class HolderAndImpact(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws next contradiction "))
        self.root = self.tmp / "root"; (self.root / live.WORK / "x").mkdir(parents=True)
        self.wd = self.root / live.WORK / "x"
        self.src = self.wd / "S.pine"
        self.sess = {"slug": "x", "work_source": str(self.src), "dataset": "d", "language": "fr", "token": "t1"}
        (self.root / live.SESSION).write_text(json.dumps(self.sess))
        self.plan, self.n = {}, 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_run(self, root, slug, dataset, graphics, lang, source=None, origin=None):
        text = Path(source).read_text(); self.n += 1; rid = "pexec-%02d" % self.n
        d = make_run(self.tmp / "runs" / rid, rid, vals=self.plan[text], src=text, shape=[0.0] * 30)
        return {"ok": True, "run_id": rid, "run_dir": str(d), "execution_status": "PINETS_EXECUTION_PASS", "error": None,
                "source_sha256": hashlib.sha256(text.encode()).hexdigest()}

    def compute(self, text, vals):
        self.plan[text] = vals; self.src.write_text(text)
        with mock.patch.object(local_test, "run", side_effect=self.fake_run), \
                mock.patch.object(local_test, "chart_component", return_value=True), \
                mock.patch.object(live, "write_work_frame", return_value=None), \
                mock.patch.object(qualify, "compare_runs", lambda root, a, b, runner=None: REAL_COMPARE(ROOT, a, b)):
            return live.compute(self.root, self.sess, "save")

    def session(self, res_vals=RES_VALS, **expect):
        self.compute(SRC, REF_VALS)
        self.src.write_text(NEW)
        live.expect(self.root, **expect)
        self.compute(NEW, res_vals)

    def next(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no program may run while recommending")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no program may run while recommending")):
            return recommend.next_check(self.root)

    def strip_holder(self):
        """The same record as one made before this lot: no holder declaration kept apart."""
        exp = json.loads((self.wd / live.EXPECT).read_text())
        for v in exp.values():
            v.pop("declared_by_holder", None)
        (self.wd / live.EXPECT).write_text(json.dumps(exp))

    def test_declared_unchanged_by_the_holder_but_allowed_by_the_impact(self):
        self.session(unchanged=["values", "signals", "objects", "styles"], from_impact=True, note="neutral refactor")
        exp = json.loads((self.wd / live.EXPECT).read_text())[hashlib.sha256(NEW.encode()).hexdigest()]
        self.assertEqual(exp["declared_by_holder"], {"change": [], "unchanged": ["objects", "signals", "styles", "values"]})
        self.assertEqual(exp["outputs"]["RSI"]["status"], "may-change")           # the prediction is kept as recorded
        r = self.next(); n = r["next_check"]
        self.assertEqual((n["kind"], n["series"], n["bar"]), ("read-bar", "RSI", 9))
        self.assertEqual(n["bars"], {"first_difference": 9, "first_difference_kind": "reference-only", "first_value_difference": 19})
        self.assertIn("RSI differs although the holder declared values unchanged; the impact prediction was may-change", n["reason"])
        self.assertIn("first established divergence at bar 9 (a value in the reference run only); first difference between "
                      "two defined values at bar 19", n["reason"])
        self.assertEqual((n["contradiction"]["predicted"], n["contradiction"]["facet"]), ("may-change", "values"))
        self.assertTrue(n["contradiction"]["because"]); self.assertNotIn("['", n["reason"])
        self.assertIn("Claude Code's", n["judgement"])
        rows = {x["output"]: x for x in r["outputs_observed"]}
        self.assertTrue(rows["RSI"]["announced_unchanged_by_holder"]); self.assertEqual(rows["RSI"]["predicted"], "may-change")
        self.assertNotIn("announced_unchanged_by_holder", rows["Upper"])
        self.assertTrue(rows["Upper"]["observed"].startswith("identical on the 30 bars"))
        self.assertEqual(r["expectation_origin"]["holder_declaration_recorded"], True)
        self.assertEqual(r["expectation_origin"]["added_by_impact"]["may_change"], ["signals", "values"])

    def test_intended_change_still_concludes_as_before(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        r = self.next()
        self.assertNotIn("contradiction", r["next_check"])
        self.assertNotIn("announced_unchanged_by_holder", json.dumps(r["outputs_observed"]))
        self.strip_holder()
        old = self.next()
        self.assertEqual(r["next_check"], old["next_check"])
        self.assertEqual(r["outputs_observed"], old["outputs_observed"])

    def test_impact_alone_keeps_its_answer(self):
        self.session(from_impact=True, note="RSI 14 -> 21")
        r = self.next(); self.strip_holder(); old = self.next()
        self.assertEqual((r["next_check"], r["missing"]), (old["next_check"], old["missing"]))
        self.assertEqual(r["expectation_origin"]["declared_by_holder"], {"change": [], "unchanged": []})

    def test_record_made_before_keeps_its_answer_and_gets_no_intention(self):
        self.session(unchanged=["values", "signals", "objects", "styles"], from_impact=True, note="neutral refactor")
        self.strip_holder()
        r = self.next()
        self.assertNotIn("contradiction", r["next_check"])
        self.assertNotEqual(r["next_check"]["kind"], "read-bar")
        self.assertFalse(r["expectation_origin"]["holder_declaration_recorded"])
        self.assertIn("no contradiction with the holder's word is established from it", r["expectation_origin"]["note"])
        self.assertNotIn("announced_unchanged_by_holder", json.dumps(r["outputs_observed"]))

    def test_unmeasured_output_declared_unchanged_is_not_a_contradiction(self):
        self.session(res_vals=REF_VALS, unchanged=["values"], from_impact=True, note="neutral")
        exp = json.loads((self.wd / live.EXPECT).read_text())
        exp[hashlib.sha256(NEW.encode()).hexdigest()]["outputs"]["plot@9"] = {"status": "may-change", "facet": "values", "site": "plot@9", "lines": [9]}
        (self.wd / live.EXPECT).write_text(json.dumps(exp))
        n = self.next()["next_check"]
        self.assertEqual(n["kind"], "incomplete-proof"); self.assertIn("plot@9", n["outputs"])
        self.assertNotIn("contradiction", n)

    def test_not_comparable_runs_stay_not_comparable(self):
        self.compute(SRC, REF_VALS)
        self.src.write_text(NEW)
        live.expect(self.root, unchanged=["values", "signals", "objects", "styles"], from_impact=True, note="neutral")
        self.compute(NEW, RES_VALS)
        rewrite_run(self.tmp / "runs" / "pexec-02", days=365)               # result on another dataset (still valid)
        lt = live._read_json(self.wd / "latest.json")
        lt["qualification"] = qualify.qualify(ROOT, self.tmp / "runs" / "pexec-02", self.tmp / "runs" / "pexec-01")
        live._write_json(self.wd / "latest.json", lt)
        r = self.next(); n = r["next_check"]
        self.assertEqual((n["kind"], n["reasons"]), ("not-comparable", ["dataset_sha256"]))
        self.assertNotIn("contradiction", n); self.assertNotIn("bar", n)


if __name__ == "__main__":
    unittest.main()
