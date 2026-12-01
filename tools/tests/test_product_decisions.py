# SPDX-License-Identifier: Apache-2.0
"""F3: the holder's development decisions per product (scripts/<product>/DECISIONS.md, spec §49): recorded only with
the token of the exact proposal the holder confirmed; append-only history (replacement names a successor, revocation
may leave a subject without a decision in force); evidence from the product's own judgements with today's checks;
foreign references refused without being read; no script touched; no program started."""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from tools.pws_workspace import decisions, judgement, live, local_test
from tools.tests import test_judgement as TJ
from tools.tests import test_product_judgements as TPJ
import unittest

SECRET = "MY-PRIVATE-FREE-REASON-77"


class Decisions(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry, read_spied, vault_files = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session, TPJ.ProductJudgements.new_run,
        TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry, TPJ.ProductJudgements.read_spied, TPJ.ProductJudgements.vault_files)
    read = TPJ.ProductJudgements.read

    def judgements(self):
        """alpha: Last UNEXPECTED against a neutral refactor (declared t1) and Last EXPECTED against an intended change
        (declared t2), on the same runs and revision; vault: one judgement of its own."""
        ref, res = self.new_run("alpha", "r1", TPJ.REF_SRC), self.new_run("alpha", "r2", TPJ.RES_SRC)
        ju = self.entry("alpha", ref, res, jid="ju", verdict="UNEXPECTED", because=SECRET)
        je = self.entry("alpha", ref, res, jid="je", verdict="EXPECTED", because=SECRET)
        je["expectation"] = dict(je["expectation"], declared_at="2026-11-28T10:00:00Z", change=["values"], unchanged=[],
                                 declared_by_holder={"change": ["values"], "unchanged": []})
        self.record("alpha", ju, je)
        s = self.new_run("vault", "s1", TPJ.REF_SRC)
        self.record("vault", self.entry("vault", s, s, jid="vault-secret-judgement"))
        return ref, res

    def cli(self, *a):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")):
            fn = {"propose": decisions.propose, "record": decisions.record, "list": decisions.listing}[a[0]]
            return json.loads(json.dumps(fn(self.root, *a[1:-1], **a[-1]) if isinstance(a[-1], dict) else fn(self.root, *a[1:])))

    def dfile(self):
        return self.root / "scripts" / "alpha" / decisions.FILE

    def d001(self):
        p = self.cli("propose", "alpha", {"subject": "length", "decision": "keep length = 10", "rationale": "neutral refactor",
                                          "scope": "Last values", "evidence": ["ju"], "limited_by": ["je"]})
        self.assertTrue(p["ok"], p)
        return p, self.cli("record", "alpha", p["token"])

    def test_nothing_is_recorded_without_the_confirmed_token_and_no_script_is_touched(self):
        self.judgements()
        src = next((self.root / "scripts" / "alpha").glob("*.pine")); before = src.read_bytes()
        wd = live.work_dir(self.root, "vault"); work = (wd / "W.pine").read_bytes(); sess = (self.root / live.SESSION).read_bytes()
        p = self.cli("propose", "alpha", {"subject": "length", "decision": "keep length = 10", "rationale": "r", "evidence": ["ju"]})
        self.assertFalse(self.dfile().exists())                       # a proposal writes nothing in the product
        self.assertIn("```json", p["would_append"]); self.assertIn("only after the holder confirmed", p["to_record"])
        for bad in (None, "", "0" * 16):
            r = self.cli("record", "alpha", bad)
            self.assertFalse(r["recorded"]); self.assertIn("token does not match", r["refused"])
        self.assertFalse(self.dfile().exists())
        r = self.cli("record", "alpha", p["token"])
        self.assertTrue(r["recorded"]); self.assertEqual(r["records"][0]["id"], "D-001")
        self.assertEqual((src.read_bytes(), (wd / "W.pine").read_bytes(), (self.root / live.SESSION).read_bytes()), (before, work, sess))
        self.assertIn("no pending proposal", self.cli("record", "alpha", p["token"])["refused"])     # used once

    def test_replacement_keeps_the_original_entry_and_names_the_successor(self):
        self.judgements(); self.d001()
        first = self.dfile().read_text()
        p = self.cli("propose", "alpha", {"subject": "length", "decision": "adopt length = 20 as an intended change",
                                          "rationale": "the change of length is wanted", "evidence": ["je"], "supersedes": "D-001"})
        self.assertEqual(p["proposal"]["replaces"], "D-001")
        self.cli("record", "alpha", p["token"])
        text = self.dfile().read_text()
        self.assertTrue(text.startswith(first))                       # the original entry is kept, byte for byte
        r = self.cli("list", "alpha")
        d1, d2 = r["decisions"]
        self.assertEqual((d1["status"]["status"], d1["status"]["event"]["by"], d1["status"]["event"]["id"]), ("replaced", "D-002", "E-001"))
        self.assertEqual((d2["status"]["status"], r["subjects"]["length"]["in_force"]), ("in force", ["D-002"]))
        self.assertEqual([(x["judgement"], x["role"], x["recorded"]["verdict"]) for x in d1["evidence_now"]],
                         [("ju", "supports", "UNEXPECTED"), ("je", "limits-scope", "EXPECTED")])
        self.assertIn("scope limited by (counter-example, not a revocation) judgement je: Last EXPECTED", d1["reading"])
        self.assertIn("D-001 (", d1["reading"]); self.assertIn("replaced by D-002", d1["reading"])
        self.assertTrue(all(x["available"] for x in d1["evidence_now"]))
        self.assertNotIn(SECRET, json.dumps(r))                       # the free texts of judgements stay withheld

    def test_revocation_without_successor_and_another_subject(self):
        self.judgements(); self.d001()
        p = self.cli("propose", "alpha", {"subject": "colour", "decision": "keep purple", "rationale": "readability"})
        self.cli("record", "alpha", p["token"])
        r = self.cli("list", "alpha")
        self.assertEqual(r["subjects"]["length"]["in_force"], ["D-001"])          # another subject leaves it in force
        p = self.cli("propose", "alpha", {"revoke": "D-001", "rationale": "the question is open again"})
        self.assertEqual(p["proposal"]["after_it"], "no decision in force on 'length'")
        self.cli("record", "alpha", p["token"])
        r = self.cli("list", "alpha")
        self.assertEqual((r["decisions"][0]["status"]["status"], r["subjects"]["length"]["in_force"], r["subjects"]["length"]["note"]),
                         ("revoked", [], "no decision in force on 'length'"))
        self.assertEqual(r["subjects"]["colour"]["in_force"], ["D-002"])
        self.assertIn("revoked on", r["decisions"][0]["reading"]); self.assertIn("no successor", r["decisions"][0]["reading"])
        for args, why in (({"revoke": "D-001", "rationale": "x"}, "already revoked"),
                          ({"subject": "length", "decision": "x", "rationale": "x", "supersedes": "D-001"}, "only a decision in force"),
                          ({"subject": "length", "decision": "x", "rationale": "x", "supersedes": "D-009"}, "no decision D-009"),
                          ({"subject": "size", "decision": "x", "rationale": "x", "supersedes": "D-002"}, "a replacement keeps the subject")):
            self.assertIn(why, self.cli("propose", "alpha", args)["refused"])

    def test_foreign_or_unknown_judgement_refused_without_reading_the_other_product(self):
        self.judgements()
        opened, real = [], Path.open
        def spy(p, *a, **k):
            opened.append(str(Path(p).resolve())); return real(p, *a, **k)
        with mock.patch.object(Path, "open", spy):
            r = self.cli("propose", "alpha", {"subject": "length", "decision": "x", "rationale": "x", "evidence": ["vault-secret-judgement"]})
        self.assertIn("no judgement vault-secret-judgement among the judgements of alpha", r["refused"])
        self.assertEqual(self.vault_files(opened), [])
        self.assertFalse(self.dfile().exists())
        self.assertFalse(self.cli("propose", "nope", {"subject": "a", "decision": "b", "rationale": "c"})["ok"])

    def test_missing_run_keeps_decision_and_status_and_reports_evidence_unavailable(self):
        ref, res = self.judgements(); self.d001()
        shutil.rmtree(ref["run_dir"])
        d = self.cli("list", "alpha")["decisions"][0]
        self.assertEqual((d["status"]["status"], d["recorded"]["decision"]), ("in force", "keep length = 10"))
        x = d["evidence_now"][0]
        self.assertEqual((x["available"], x["why"]), (False, "evidence unavailable: the reference run is missing"))
        self.assertEqual(x["recorded"]["revision_sha256"], res["revision_sha256"])
        self.assertIn("evidence unavailable: the reference run is missing", d["reading"])

    def test_file_changed_since_the_proposal_and_unreadable_entries(self):
        self.judgements()
        p = self.cli("propose", "alpha", {"subject": "length", "decision": "x", "rationale": "x"})
        self.dfile().write_text("# edited by hand\n")
        self.assertIn("changed since the proposal", self.cli("record", "alpha", p["token"])["refused"])
        self.dfile().write_text("## D-001 · x · y\n\n```json\n{not json}\n```\n")
        self.assertIn("unreadable entries (D-001)", self.cli("propose", "alpha", {"subject": "a", "decision": "b", "rationale": "c"})["refused"])

    def test_decisions_file_link_to_the_other_product_is_not_read(self):
        self.judgements()
        (self.root / "scripts" / "vault" / decisions.FILE).write_text("vault private decisions")
        os.symlink(self.root / "scripts" / "vault" / decisions.FILE, self.dfile())
        r = self.cli("list", "alpha")
        self.assertFalse(r["ok"]); self.assertIn("leads out of the product", r["reason"]); self.assertNotIn("private", json.dumps(r))


class TwoExpectations(unittest.TestCase):
    """A judgement replaces only a previous one of the same output, revision and declared expectation."""
    setUp, tearDown, fake_run, compute, session, judge, files = (
        TJ.Judgement.setUp, TJ.Judgement.tearDown, TJ.Judgement.fake_run, TJ.Judgement.compute, TJ.Judgement.session,
        TJ.Judgement.judge, TJ.Judgement.files)

    def test_judgements_against_different_expectations_both_stand(self):
        self.session(unchanged=["values"], from_impact=True, note="neutral")
        a = self.judge("RSI", "UNEXPECTED", "x")["judgement"]["id"]
        live.expect(self.root, change=["values"], from_impact=True, note="intended")
        b = self.judge("RSI", "EXPECTED", "x")
        self.assertEqual(b["superseded"], [])
        c = self.judge("RSI", "EXPECTED", "again")
        self.assertEqual(c["superseded"], [b["judgement"]["id"]])
        rows = {x["id"]: x["history"]["position"] for x in judgement.judgements(self.root)["judgements"]}
        self.assertEqual((rows[a], rows[b["judgement"]["id"]], rows[c["judgement"]["id"]]),
                         ("latest recorded for this output, revision and expectation", "replaced",
                          "latest recorded for this output, revision and expectation"))


if __name__ == "__main__":
    unittest.main()
