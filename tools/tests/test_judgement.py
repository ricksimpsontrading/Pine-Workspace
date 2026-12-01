# SPDX-License-Identifier: Apache-2.0
"""Claude Code's judgement of an examined result (spec 24.4.9): recorded beside the expectation and the
facts, bound to the output, the expectation, both runs and their revisions; refused before the result;
readable after a new save; UNRESOLVED only when the effect is not measured; no program started."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import judgement, live, local_test, qualify, recommend
from tools.tests.test_adaptive_loop import make_run
from tools.tests.test_impact import BASE
from tools.tests.test_next_check import REAL_COMPARE, ROOT

SRC = BASE.replace('"Overbought"', '"Sig"')
NEW = SRC.replace("ta.rsi(close, 14)", "ta.rsi(close, 21)")
REF_VALS = [None] * 9 + [40.0 + i for i in range(21)]
RES_VALS = [None] * 19 + [60.0 + i for i in range(11)]


class Judgement(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws judgement "))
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
        d = make_run(self.root / local_test.RUNTIME / "x" / rid, rid, vals=self.plan[text], src=text, shape=[0.0] * 30)
        return {"ok": True, "run_id": rid, "run_dir": str(d), "execution_status": "PINETS_EXECUTION_PASS", "error": None,
                "source_sha256": hashlib.sha256(text.encode()).hexdigest()}

    def compute(self, text, vals):
        self.plan[text] = vals; self.src.write_text(text)
        with mock.patch.object(local_test, "run", side_effect=self.fake_run), \
                mock.patch.object(local_test, "chart_component", return_value=True), \
                mock.patch.object(live, "write_work_frame", return_value=None), \
                mock.patch.object(qualify, "compare_runs", lambda root, a, b, runner=None: REAL_COMPARE(ROOT, a, b)):
            return live.compute(self.root, self.sess, "save")

    def session(self, **expect):
        self.compute(SRC, REF_VALS)
        self.src.write_text(NEW)
        live.expect(self.root, **expect)
        self.compute(NEW, RES_VALS)

    def judge(self, *a):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no program may be started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no program may be started")):
            return judgement.judge(self.root, *a)

    def files(self):
        return {f: (self.wd / f).read_bytes() for f in (live.EXPECT, "latest.json")}

    def test_refused_before_the_result_exists(self):
        self.compute(SRC, REF_VALS)
        self.src.write_text(NEW)
        live.expect(self.root, unchanged=["values"], note="neutral refactor")
        r = self.judge("RSI", "UNEXPECTED", "too early")
        self.assertFalse(r["recorded"])
        self.assertIn("does not exist yet (not computed): there is nothing to judge", r["refused"])
        self.assertFalse((self.wd / judgement.FILE).exists())

    def test_refused_without_an_expectation(self):
        self.compute(SRC, REF_VALS)
        self.compute(NEW, RES_VALS)
        r = self.judge("RSI", "EXPECTED", "changed as asked")
        self.assertIn("no expectation was declared", r["refused"])

    def test_neutral_refactor_unexpected_value_and_conforming_identical_output(self):
        self.session(unchanged=["values", "signals", "objects", "styles"], note="refactor announced as neutral")
        before = self.files()
        r = self.judge("RSI", "UNEXPECTED", "announced neutral, the period changed at line 3")
        self.assertTrue(r["recorded"]); j = r["judgement"]
        self.assertEqual(self.files(), before)                       # expectation and facts untouched
        self.assertEqual((j["verdict"], j["output"], j["revision_sha256"]), ("UNEXPECTED", "RSI", hashlib.sha256(NEW.encode()).hexdigest()))
        self.assertEqual((j["runs"]["reference"]["run_id"], j["runs"]["result"]["run_id"]), ("pexec-01", "pexec-02"))
        self.assertEqual(j["runs"]["reference"]["revision_sha256"], hashlib.sha256(SRC.encode()).hexdigest())
        self.assertEqual(j["expectation"]["unchanged"], ["objects", "signals", "styles", "values"])
        self.assertFalse(j["expectation"]["result_already_finished"])
        self.assertTrue(j["against"]["facet_announced_unchanged_but_changed"])
        self.assertEqual((j["against"]["intended_to_change"], j["against"]["impact_may_change"]), ([], []))
        self.assertEqual(j["facts"]["bars"]["reference_only"], [[9, 18]]); self.assertEqual(j["facts"]["bars"]["first_value_difference"], 19)
        self.assertEqual(j["next_check_at_judgement"]["kind"], "read-bar")      # next's advice kept beside, not as the judgement
        k = self.judge("Upper", "EXPECTED", "identical on the 30 bars, as announced")
        self.assertEqual(k["judgement"]["facts"]["observed"], "identical on the 30 bars defined in both runs (measured in both results)")
        self.assertFalse(k["judgement"]["against"]["facet_announced_unchanged_but_changed"])
        rows = judgement.judgements(self.root)
        self.assertEqual([(x["historical"]["output"], x["historical"]["verdict"], x["history"]["position"],
                           x["history"]["about_the_active_session_revision"]) for x in rows["judgements"]],
                         [("RSI", "UNEXPECTED", "latest recorded for this output, revision and expectation", True),
                          ("Upper", "EXPECTED", "latest recorded for this output, revision and expectation", True)])
        self.assertEqual((rows["product"]["slug"], rows["product"]["read_from"]), ("x", "active session"))
        self.assertEqual(self.files(), before)

    def test_intended_change_expected(self):
        self.session(from_impact=True, note="RSI 14 -> 21")
        r = self.judge("RSI", "EXPECTED", "the period was meant to change")
        self.assertTrue(r["recorded"])
        self.assertEqual(r["judgement"]["against"]["impact_inventory"]["status"], "may-change")
        self.assertEqual((r["judgement"]["against"]["intended_to_change"], r["judgement"]["against"]["impact_may_change"]), ([], ["signals", "values"]))
        now = recommend.next_check(self.root)["next_check"]            # next's advice is kept as it was, beside the verdict
        self.assertEqual(r["judgement"]["next_check_at_judgement"]["kind"], now["kind"])
        self.assertEqual(r["judgement"]["verdict"], "EXPECTED")

    def test_readable_after_a_new_save_with_its_original_references(self):
        self.session(unchanged=["values"], note="neutral")
        self.judge("RSI", "UNEXPECTED", "period changed")
        self.src.write_text(NEW + "// saved again\n")
        rows = judgement.judgements(self.root)
        j = rows["judgements"][0]
        self.assertEqual((j["history"]["about_the_active_session_revision"], j["history"]["position"]),
                         (False, "latest recorded for this output, revision and expectation"))
        self.assertEqual(j["historical"]["revision_sha256"], hashlib.sha256(NEW.encode()).hexdigest())
        self.assertEqual((j["check_now"]["reference"]["state"], j["check_now"]["result"]["state"]),
                         ("present, consistent with its record", "present, consistent with its record"))
        self.assertEqual(rows["for_requested_revision"], [])
        self.assertIn("does not exist yet", self.judge("RSI", "EXPECTED", "new revision")["refused"])

    def test_a_new_judgement_replaces_the_previous_one_without_erasing_it(self):
        self.session(unchanged=["values"], note="neutral")
        first = self.judge("RSI", "UNRESOLVED", "first reading")["judgement"]["id"]
        second = self.judge("RSI", "UNEXPECTED", "second reading")
        self.assertEqual(second["superseded"], [first])
        rows = judgement.judgements(self.root)["judgements"]
        self.assertEqual([(x["historical"]["verdict"], x["history"]["position"]) for x in rows],
                         [("UNRESOLVED", "replaced"), ("UNEXPECTED", "latest recorded for this output, revision and expectation")])
        self.assertEqual((rows[0]["history"]["replaced_by"]["id"], rows[1]["history"]["replaces"]),
                         (second["judgement"]["id"], [first]))

    def test_unmeasured_output_only_unresolved(self):
        self.session(from_impact=True, note="RSI 14 -> 21")
        exp = json.loads((self.wd / live.EXPECT).read_text())
        rev = hashlib.sha256(NEW.encode()).hexdigest()
        exp[rev]["outputs"]["plot@9"] = {"status": "may-change", "facet": "values", "site": "plot@9", "lines": [9]}
        (self.wd / live.EXPECT).write_text(json.dumps(exp))
        r = self.judge("plot@9", "EXPECTED", "meant to change")
        self.assertIn("is not measured", r["refused"]); self.assertIn("only UNRESOLVED can be recorded", r["refused"])
        self.assertTrue(self.judge("plot@9", "UNRESOLVED", "no unique title: not measured")["recorded"])

    def test_verdict_reason_and_output_are_checked(self):
        self.session(unchanged=["values"], note="neutral")
        self.assertIn("must be EXPECTED, UNEXPECTED or UNRESOLVED", self.judge("RSI", "PASS", "x")["refused"])
        self.assertIn("needs its reason", self.judge("RSI", "EXPECTED", " ")["refused"])
        self.assertIn("no output 'Nope'", self.judge("Nope", "EXPECTED", "x")["refused"])


if __name__ == "__main__":
    unittest.main()
