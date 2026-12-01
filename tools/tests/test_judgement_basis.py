# SPDX-License-Identifier: Apache-2.0
"""F2: the structured basis recorded with a judgement of Claude Code — the output, the expectation declared for
its facet and the facts Claude Code cites, each reference verified by PWS from the judgement's own runs; at
rereading, the basis of that time told apart from what is still verifiable; no basis attributed to older
judgements; a foreign or incoherent basis not given back; no program started."""
import hashlib
import json
import shutil
import unittest
from pathlib import Path

from tools.pws_workspace import judgement, judgement_basis, live, local_test
from tools.tests import test_judgement as TJ

LINE3_REF, LINE3_NEW = "r = ta.rsi(close, 14)", "r = ta.rsi(close, 21)"


class Basis(unittest.TestCase):
    """Session on product x (runs under pine-local-test/x/): reference RSI defined from bar 9, result from bar 19.
    The fixture methods are those of test_judgement (borrowed, so that its tests are not run twice)."""
    setUp, tearDown, fake_run, compute, session, judge, files = (
        TJ.Judgement.setUp, TJ.Judgement.tearDown, TJ.Judgement.fake_run, TJ.Judgement.compute, TJ.Judgement.session,
        TJ.Judgement.judge, TJ.Judgement.files)

    def rows(self):
        return judgement.judgements(self.root)["judgements"]

    def run_dir(self, role, j):
        return self.root / local_test.RUNTIME / "x" / j["runs"][role]["run_id"]

    def test_neutral_refactor_basis_recorded_and_given_back(self):
        self.session(unchanged=["values", "signals", "objects", "styles"], from_impact=True, note="neutral")
        before = self.files()
        r = self.judge("RSI", "UNEXPECTED", "MY-FREE-REASON-42", ["bar:9,bar:19", "line:3"])
        self.assertTrue(r["recorded"], r); b = r["judgement"]["basis"]
        self.assertEqual(self.files(), before)
        self.assertEqual((b["schema"], b["output"], b["verdict"], b["verdict_chosen_by"]),
                         (judgement_basis.SCHEMA, "RSI", "UNEXPECTED", "Claude Code"))
        self.assertEqual((b["expectation"]["facet"], b["expectation"]["declared_by_holder"], b["expectation"]["impact"]["status"]),
                         ("values", "unchanged", "may-change"))
        self.assertEqual(b["evidence"], [
            {"kind": "bar", "bar": 9, "reference": 40.0, "result": None, "relation": "a value in the reference run only"},
            {"kind": "bar", "bar": 19, "reference": 50.0, "result": 60.0, "relation": "two different values"},
            {"kind": "line", "line": 3, "in_reference": True, "in_result": True, "changed_between_revisions": True,
             "reference_sha256": hashlib.sha256(LINE3_REF.encode()).hexdigest(),
             "result_sha256": hashlib.sha256(LINE3_NEW.encode()).hexdigest()}])
        self.assertEqual(b["missing_proof"], [])
        self.assertEqual(b["revisions"]["result"], hashlib.sha256(TJ.NEW.encode()).hexdigest())
        k = self.judge("Upper", "EXPECTED", "free text", ["identical"])
        self.assertEqual(k["judgement"]["basis"]["evidence"], [{"kind": "identical", "bars": 30, "bars_defined_in_both": 30,
                                                                "no_value_in_either": []}])
        row = self.rows()[0]
        self.assertEqual(row["historical"]["basis"], b)
        self.assertEqual([(x["kind"], x.get("state")) for x in row["check_now"]["basis"]],
                         [("bar", "confirmed"), ("bar", "confirmed"), ("line", "confirmed")])
        self.assertEqual((row["check_now"]["basis"][2]["reference_text"], row["check_now"]["basis"][2]["result_text"]), (LINE3_REF, LINE3_NEW))
        text = row["basis_reading"]
        for part in ("RSI UNEXPECTED — basis recorded at judgement time (verdict chosen by Claude Code, references verified by PWS)",
                     "the holder declared values unchanged; impact prediction: may-change",
                     "bar 9: reference 40.0, result no value (a value in the reference run only)",
                     "bar 19: reference 50.0, result 60.0 (two different values)", "line 3 changed between the revisions",
                     "checked now: bar 9 confirmed; bar 19 confirmed; line 3 confirmed"):
            self.assertIn(part, text)
        self.assertNotIn("MY-FREE-REASON-42", json.dumps(row))               # the free reason stays on disk only
        self.assertIn("MY-FREE-REASON-42", (self.wd / judgement.FILE).read_text())

    def test_intended_change_same_runs_expected(self):
        self.session(change=["values"], from_impact=True, note="RSI 14 -> 21")
        b = self.judge("RSI", "EXPECTED", "x", ["bar:9", "bar:19", "line:3"])["judgement"]["basis"]
        self.assertEqual((b["verdict"], b["expectation"]["declared_by_holder"]), ("EXPECTED", "change"))
        self.assertEqual([e.get("relation") for e in b["evidence"][:2]], ["a value in the reference run only", "two different values"])
        self.assertIn("the holder declared values to change", self.rows()[0]["basis_reading"])

    def test_unverifiable_references_are_refused(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        for cite, why in ((["bar:30"], "bar 30 is outside the 30 bars"), (["line:99"], "line 99 is in neither source"),
                          (["identical"], "RSI is not identical in the two runs (first difference at bar 9)"),
                          (["bars:3"], "cannot read the cited fact 'bars:3'"),
                          (["bar:x"], "cannot read the cited fact 'bar:x'")):
            r = self.judge("RSI", "UNEXPECTED", "x", cite)
            self.assertFalse(r["recorded"]); self.assertIn(why, r["refused"])
        self.assertIn("no numeric series", self.judge("Lower", "UNRESOLVED", "x", ["bar:3"])["refused"])   # absent from the runs
        self.assertFalse((self.wd / judgement.FILE).exists())

    def test_unresolved_designates_the_missing_proof(self):
        self.session(from_impact=True, note="RSI 14 -> 21")
        exp = json.loads((self.wd / live.EXPECT).read_text()); rev = hashlib.sha256(TJ.NEW.encode()).hexdigest()
        exp[rev]["outputs"]["plot@9"] = {"status": "may-change", "facet": "values", "site": "plot@9", "lines": [9]}
        (self.wd / live.EXPECT).write_text(json.dumps(exp))
        b = self.judge("plot@9", "UNRESOLVED", "x")["judgement"]["basis"]
        self.assertEqual([m["kind"] for m in b["missing_proof"]], ["output-not-measured"])
        self.assertIn("not comparable", b["missing_proof"][0]["limit"])
        row = self.rows()[0]
        self.assertTrue(row["check_now"]["basis"][0]["state"].startswith("still missing: "))
        self.assertIn("missing proof: output-not-measured", row["basis_reading"])

    def test_missing_or_changed_run_keeps_verdict_and_basis_names_the_lost_check(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        j = self.judge("RSI", "UNEXPECTED", "x", ["bar:9,bar:19,line:3"])["judgement"]
        rep = self.run_dir("result", j) / "run.json"; d = json.loads(rep.read_text())
        d["normalized"]["plots"]["RSI"][20]["v"] = 1.0; rep.write_text(json.dumps(d))
        row = self.rows()[0]
        self.assertEqual((row["historical"]["verdict"], row["historical"]["basis"]["evidence"][1]["bar"]), ("UNEXPECTED", 19))
        self.assertEqual([x.get("why") or x.get("state") for x in row["check_now"]["basis"]],
                         ["not verifiable now: the result run is changed: normalized_payload"] * 2 + ["confirmed"])
        shutil.rmtree(self.run_dir("reference", j))
        row = self.rows()[0]
        self.assertEqual(row["historical"]["basis"]["evidence"][0]["reference"], 40.0)          # recorded then, kept
        self.assertIn("bar 9 not verifiable now: the reference run is missing; the result run is changed: normalized_payload",
                      row["basis_reading"])
        self.assertIn("line 3 not verifiable now: the reference run is missing", row["basis_reading"])

    def test_older_judgement_gets_no_basis(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        self.judge("RSI", "UNEXPECTED", "x", ["bar:9"])
        data = json.loads((self.wd / judgement.FILE).read_text()); del data["judgements"][0]["basis"]
        (self.wd / judgement.FILE).write_text(json.dumps(data))
        row = self.rows()[0]
        self.assertEqual((row["historical"]["basis"], row["check_now"]["basis"], row["basis_reading"]), (None, None, None))
        self.assertIn("recorded without a structured basis", row["record_limits"][-1])

    def test_incoherent_or_foreign_basis_is_not_given_back(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        self.judge("RSI", "UNEXPECTED", "x", ["bar:9"])
        data = json.loads((self.wd / judgement.FILE).read_text())
        data["judgements"][0]["basis"]["runs"]["reference"] = "pexec-other-product"
        data["judgements"][0]["basis"]["evidence"][0]["reference"] = 123.456
        (self.wd / judgement.FILE).write_text(json.dumps(data))
        row = self.rows()[0]; text = json.dumps(row)
        self.assertIn("incoherent basis: the basis names another reference run than the judgement", row["historical"]["basis"]["withheld"])
        self.assertNotIn("pexec-other-product", text); self.assertNotIn("123.456", text)
        self.assertIsNone(row["basis_reading"])

    def test_basis_refused_when_a_run_is_outside_the_product(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        lt = json.loads((self.wd / "latest.json").read_text())
        moved = self.tmp / "elsewhere" / "pexec-01"
        shutil.copytree(lt["qualification"]["compared_with"]["run_dir"], moved)
        lt["qualification"]["compared_with"]["run_dir"] = str(moved)
        (self.wd / "latest.json").write_text(json.dumps(lt))
        r = self.judge("RSI", "UNEXPECTED", "x", ["bar:9"])
        self.assertIn("not in the product's folder: no structured basis can refer to it", r["refused"])


if __name__ == "__main__":
    unittest.main()
