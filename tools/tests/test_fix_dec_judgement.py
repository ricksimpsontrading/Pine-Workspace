# SPDX-License-Identifier: Apache-2.0
"""Judgements: what a cited fact shows about the judged change, line facts bound to their revision, incomplete runs,
the reference an expectation was declared against, and the holder's own unchanged facets. Fixtures only: no program
is started."""
import hashlib
import json
import os
import shutil
import unittest
from pathlib import Path

from tools.pws_workspace import judgement, judgement_basis, live, local_test
from tools.tests import test_judgement as TJ
from tools.tests import test_product_judgements as TPJ

NOT_SHOWN = "the cited fact confirms both runs have no value at bar 5; it does not show the judged change"


class CitedFactAndJudgedChange(unittest.TestCase):
    """A bar with no value in either run is a true fact, but it does not show a change of values."""
    setUp, tearDown, fake_run, compute, session, judge, files = (
        TJ.Judgement.setUp, TJ.Judgement.tearDown, TJ.Judgement.fake_run, TJ.Judgement.compute, TJ.Judgement.session,
        TJ.Judgement.judge, TJ.Judgement.files)

    def rows(self):
        return judgement.judgements(self.root)["judgements"]

    def test_value_change_judged_on_a_bar_without_value_is_qualified_not_probative(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        r = self.judge("RSI", "EXPECTED", "period change", ["bar:5"])
        self.assertTrue(r["recorded"], r)
        b = r["judgement"]["basis"]
        e = b["evidence"][0]
        self.assertEqual((e["relation"], e["shows_the_judged_change"], e["reading"]), ("no value in either run", False, NOT_SHOWN))
        self.assertEqual(b["not_probative"]["facts"], ["bar:5"])
        self.assertIn("not probative for this verdict", b["not_probative"]["for_the_verdict"])
        self.assertIn(NOT_SHOWN, r["basis_warning"])
        text = self.rows()[0]["basis_reading"]
        self.assertIn("bar 5: reference no value, result no value (no value in either run; %s)" % NOT_SHOWN, text)
        self.assertIn("not probative for this verdict", text)
        self.assertIn("checked now: bar 5 confirmed (both runs have no value at bar 5, which does not show the judged change)", text)
        self.assertNotIn("bar 5 confirmed.", text)

    def test_a_judgement_recorded_before_the_qualification_is_qualified_at_reading(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        self.judge("RSI", "EXPECTED", "period change", ["bar:5"])
        data = json.loads((self.wd / judgement.FILE).read_text())
        b = data["judgements"][0]["basis"]
        for k in ("shows_the_judged_change", "reading"):
            del b["evidence"][0][k]
        del b["not_probative"]
        (self.wd / judgement.FILE).write_text(json.dumps(data))
        row = self.rows()[0]
        self.assertIn(NOT_SHOWN, row["basis_reading"])
        self.assertIn("not probative for this verdict", row["basis_reading"])
        self.assertEqual(row["check_now"]["basis"][0]["shows_the_judged_change"], False)

    def test_equal_values_do_not_show_the_change_and_a_differing_bar_still_does(self):
        res = list(TJ.RES_VALS); res[25] = TJ.REF_VALS[25]
        self.compute(TJ.SRC, TJ.REF_VALS)
        self.src.write_text(TJ.NEW)
        live.expect(self.root, change=["values"], from_impact=True, note="RSI 14 -> 21")
        self.compute(TJ.NEW, res)
        b = self.judge("RSI", "EXPECTED", "x", ["bar:25", "bar:19"])["judgement"]["basis"]
        self.assertEqual(b["evidence"][0]["reading"],
                         "the cited fact confirms both runs have the same value at bar 25; it does not show the judged change")
        self.assertNotIn("shows_the_judged_change", b["evidence"][1])
        self.assertEqual(b["not_probative"]["facts"], ["bar:25"])
        self.assertIn("only the other cited facts can show the judged change", b["not_probative"]["for_the_verdict"])

    def test_cases_already_explained_correctly_are_unchanged(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        r = self.judge("RSI", "EXPECTED", "x", ["bar:9", "bar:19"])
        self.assertNotIn("not_probative", r["judgement"]["basis"]); self.assertNotIn("basis_warning", r)
        k = self.judge("Upper", "EXPECTED", "identical", ["identical", "bar:5"])          # not a change: nothing to qualify
        self.assertNotIn("not_probative", k["judgement"]["basis"])
        self.assertNotIn("does not show", json.dumps(self.rows()))


class LineFactsBoundToTheirRevision(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session,
        TPJ.ProductJudgements.new_run, TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry)
    REF = '//@version=6\nindicator("A")\nlen = input.int(14)\nplot(ta.sma(close, len), "Last")\n'
    RES = '//@version=6\nindicator("A")\n// a comment line inserted\nlen = input.int(14)\nplot(ta.sma(close, len), "Last")\n'

    def build(self, cites):
        ref, res = self.new_run("alpha", "r1", self.REF), self.new_run("alpha", "r2", self.RES)
        refs = {k: dict(run_id=r["run_id"], revision_sha256=r["revision_sha256"],
                        rel=str(local_test.RUNTIME / "alpha" / Path(r["run_dir"]).name)) for k, r in (("reference", ref), ("result", res))}
        b, err = judgement_basis.build(self.root, "Last", "EXPECTED", {"impact": []}, None, {"measured": True},
                                       refs["reference"], refs["result"], cites, "now")
        return b, err, ref, res

    def test_a_shifted_line_is_aligned_with_its_counterpart(self):
        b, err, ref, res = self.build(["line:4"])
        self.assertIsNone(err)
        e = b["evidence"][0]
        self.assertEqual((e["line"], e["reference_line"], e["changed_between_revisions"]), (4, 3, False))
        self.assertEqual(e["reference_sha256"], e["result_sha256"])
        text = judgement_basis.describe(b, [])
        self.assertIn("line 4 of the result revision (line 3 of the reference revision) unchanged between the revisions", text)
        self.assertNotIn("line 4 changed", text)
        self.record("alpha", self.entry("alpha", ref, res, jid="j1", verdict="EXPECTED", basis=b))
        row = judgement.judgements(self.root, slug="alpha")["judgements"][0]
        now = row["check_now"]["basis"][0]
        self.assertEqual((now["state"], now["reference_text"], now["result_text"]),
                         ("confirmed", "len = input.int(14)", "len = input.int(14)"))

    def test_an_inserted_line_has_no_counterpart(self):
        b, err, _, _ = self.build(["line:3"])
        e = b["evidence"][0]
        self.assertEqual((e["reference_line"], e["in_reference"], e["changed_between_revisions"], e["reference_sha256"]),
                         (None, False, True, None))
        self.assertIn("line 3 of the result revision has no counterpart in the reference revision (added or rewritten)",
                      judgement_basis.describe(b, []))


class IncompleteRun(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session,
        TPJ.ProductJudgements.new_run, TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry)

    def test_a_file_whose_hash_is_recorded_and_that_is_missing_makes_the_run_incomplete(self):
        ref, res = self.new_run("alpha", "r1", TPJ.REF_SRC), self.new_run("alpha", "r2", TPJ.RES_SRC)
        self.record("alpha", self.entry("alpha", ref, res))
        for f in ("dataset.json", "graphics.json"):
            os.remove(Path(res["run_dir"]) / f)
        r = judgement.judgements(self.root, slug="alpha")["judgements"][0]
        c = r["check_now"]["result"]
        self.assertEqual(c["state"], "incomplete: dataset, chart_annex")
        self.assertNotEqual(c["state"], "present, consistent with its record")
        self.assertIn("result run: incomplete", r["check_now"]["remains_verifiable"][1])
        self.assertFalse(r["explanation_from_verified_runs"]["rebuilt"])
        self.assertEqual(r["check_now"]["reference"]["state"], "present, consistent with its record")

    def test_a_file_whose_hash_is_not_recorded_does_not_make_the_run_incomplete(self):
        ref, res = self.new_run("alpha", "r1", TPJ.REF_SRC), self.new_run("alpha", "r2", TPJ.RES_SRC)
        self.record("alpha", self.entry("alpha", ref, res))
        rep = Path(res["run_dir"]) / "run.json"; d = json.loads(rep.read_text()); del d["dataset_sha256"]
        rep.write_text(json.dumps(d)); os.remove(Path(res["run_dir"]) / "dataset.json")
        c = judgement.judgements(self.root, slug="alpha")["judgements"][0]["check_now"]["result"]
        self.assertEqual(c["state"], "present, consistent with its record")
        self.assertIn("not recorded in the report", c["checks"]["dataset"])


class ExpectationReference(unittest.TestCase):
    """An expectation is declared against the reference the comparison uses; after A -> X -> Y -> X the expectation
    declared on X against A is not applied to the comparison Y -> X."""
    setUp, tearDown, fake_run, compute, session, judge, files = (
        TJ.Judgement.setUp, TJ.Judgement.tearDown, TJ.Judgement.fake_run, TJ.Judgement.compute, TJ.Judgement.session,
        TJ.Judgement.judge, TJ.Judgement.files)
    Y = TJ.NEW.replace("ta.rsi(close, 21)", "ta.rsi(close, 30)")

    def back_to_x(self, **expect):
        self.compute(TJ.SRC, TJ.REF_VALS)                                       # A
        self.src.write_text(TJ.NEW)
        live.expect(self.root, **expect)                                        # declared on X, before its result
        self.compute(TJ.NEW, TJ.RES_VALS)                                       # X, compared with A
        self.compute(self.Y, [None] * 29 + [1.0])                               # Y, compared with X
        self.compute(TJ.NEW, TJ.RES_VALS)                                       # X again, compared with Y

    def test_expectation_declared_against_another_reference_is_not_used(self):
        for expect in ({"change": ["values"], "note": "RSI 14 -> 21"}, {"change": ["values"], "from_impact": True, "note": "RSI"}):
            with self.subTest(**{k: str(v) for k, v in expect.items()}):
                self.tearDown(); self.setUp()
                self.back_to_x(**expect)
                r = self.judge("RSI", "EXPECTED", "period change")
                self.assertFalse(r["recorded"], r)
                self.assertIn("was declared against the reference revision %s" % hashlib.sha256(TJ.SRC.encode()).hexdigest()[:12],
                              r["refused"])
                self.assertIn("compared with revision %s" % hashlib.sha256(self.Y.encode()).hexdigest()[:12], r["refused"])
                self.assertFalse((self.wd / judgement.FILE).exists())
                live.expect(self.root, **expect)                               # declared again, against Y
                self.assertTrue(self.judge("RSI", "EXPECTED", "period change")["recorded"])

    def test_the_reference_is_recorded_with_the_expectation(self):
        self.compute(TJ.SRC, TJ.REF_VALS)
        self.src.write_text(TJ.NEW)
        e = live.expect(self.root, unchanged=["values"], note="neutral")["expectation"]
        self.assertEqual(e["reference"]["revision_sha256"], hashlib.sha256(TJ.SRC.encode()).hexdigest())
        self.assertEqual(e["reference"]["run_id"], "pexec-01")


class AnnouncedUnchanged(unittest.TestCase):
    setUp, tearDown, fake_run, compute, session, judge, files = (
        TJ.Judgement.setUp, TJ.Judgement.tearDown, TJ.Judgement.fake_run, TJ.Judgement.compute, TJ.Judgement.session,
        TJ.Judgement.judge, TJ.Judgement.files)

    def test_announced_unchanged_is_the_holders_declaration_only(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        exp = json.loads((self.wd / live.EXPECT).read_text())[hashlib.sha256(TJ.NEW.encode()).hexdigest()]
        added = sorted(set(exp["unchanged"]) - set(exp["declared_by_holder"]["unchanged"]))
        self.assertTrue(added)                                                  # the impact inventory added facets
        a = self.judge("RSI", "EXPECTED", "x")["judgement"]["against"]
        self.assertEqual(a["announced_unchanged"], [])
        self.assertEqual(a["impact_suggested_unchanged"], added)


if __name__ == "__main__":
    unittest.main()
