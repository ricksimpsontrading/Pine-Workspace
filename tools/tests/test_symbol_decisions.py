# SPDX-License-Identifier: Apache-2.0
"""F4: `decision list --slug <product> --symbol <name>` — the decisions of ONE product tied to a Pine symbol only through
the source lines their judgements cite (structured basis, hash confirmed now), parsed in the revision: declares /
uses, the declaration by Pine scope, ambiguity; a word in a decision's texts or a comment is never a link; decisions
without cited lines are listed apart; read only."""
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import decisions, judgement, judgement_basis, live
from tools.tests import test_product_judgements as TPJ

SRC_10 = ('//@version=6\nindicator("A")\nlength = input.int(10, "Length")\nf(length) =>\n    length * 2\n'
          'plot(ta.sma(close, length), "Last")\nplot(f(3), "F")\n// length here is a comment\nplot(close, "Size")\n')
SRC_20 = SRC_10.replace("input.int(10", "input.int(20")
HOMONYM = '//@version=6\nindicator("A")\nif barstate.isfirst\n    length = 1\nelse\n    length = 2\nplot(close + length)\n'


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


class SymbolDecisions(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry, read_spied, vault_files = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session, TPJ.ProductJudgements.new_run,
        TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry, TPJ.ProductJudgements.read_spied, TPJ.ProductJudgements.vault_files)

    def judged(self, jid, output, verdict, lines, ref_src=SRC_10, res_src=SRC_20, tag=None):
        ref, res = self.new_run("alpha", "r-%s" % (tag or jid), ref_src), self.new_run("alpha", "s-%s" % (tag or jid), res_src)
        a, b = ref_src.splitlines(), res_src.splitlines()
        basis = {"schema": judgement_basis.SCHEMA, "output": output, "verdict": verdict, "verdict_chosen_by": "Claude Code",
                 "runs": {"reference": ref["run_id"], "result": res["run_id"]},
                 "revisions": {"reference": ref["revision_sha256"], "result": res["revision_sha256"]},
                 "expectation": {"output": output, "facet": "values", "declared_by_holder": "unchanged", "holder_declaration_recorded": True,
                                 "recorded_unchanged": ["values"], "recorded_change": [], "impact": {"status": "may-change"}},
                 "evidence": [{"kind": "line", "line": n, "in_reference": True, "in_result": True,
                               "changed_between_revisions": a[n - 1] != b[n - 1],
                               "reference_sha256": sha(a[n - 1]), "result_sha256": sha(b[n - 1])} for n in lines],
                 "missing_proof": []}
        return self.entry("alpha", ref, res, jid=jid, output=output, verdict=verdict, basis=basis), ref, res

    def decide(self, subject, text, evidence=(), limited_by=()):
        p = decisions.propose(self.root, "alpha", subject=subject, decision=text, rationale="fictitious test", evidence=list(evidence),
                              limited_by=list(limited_by))
        self.assertTrue(p["ok"], p)
        return decisions.record(self.root, "alpha", p["token"])["records"][0]["id"]

    def listing(self, symbol="length"):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")):
            return json.loads(json.dumps(decisions.listing(self.root, "alpha", symbol=symbol)))

    def setup_three(self):
        j1, _, _ = self.judged("j-last", "Last", "UNEXPECTED", [3])
        j2, _, _ = self.judged("j-size", "Size", "EXPECTED", [9])
        self.record("alpha", j1, j2)
        d1 = self.decide("neutralité du refactor", "the refactor announced as neutral must change no value", ["j-last"])
        d2 = self.decide("affichage de Size", "show the array length in Size", ["j-size"])
        d3 = self.decide("réglages", "length stays an input")
        return d1, d2, d3

    def test_found_despite_another_subject_and_excluded_despite_the_word(self):
        d1, d2, d3 = self.setup_three()
        files = {p: p.read_bytes() for p in (self.root / "scripts/alpha/DECISIONS.md", live.work_dir(self.root, "alpha") / judgement.FILE,
                                             self.root / live.SESSION)}
        r = self.listing()
        s = r["symbol"]
        self.assertEqual((s["linked"], [x["id"] for x in s["not_linked"]], [x["id"] for x in s["no_verifiable_link"]]), ([d1], [d2], [d3]))
        d = r["decisions"][0]
        self.assertEqual((d["id"], d["status"]["status"], d["symbol"]["state"]), (d1, "in force", "linked"))
        why = [l["why"] for l in d["symbol"]["links"]]
        self.assertIn('judgement j-last (rests on, Last UNEXPECTED) cites line 3; in revision %s (result run) that line declares '
                      'the symbol: `length = input.int(20, "Length")`' % sha(SRC_20)[:12], why[0])
        self.assertIn('in revision %s (reference run) that line declares the symbol: `length = input.int(10, "Length")`' % sha(SRC_10)[:12], why[1])
        self.assertTrue(d["evidence_now"][0]["available"])
        self.assertIn("Concerns length:", d["reading"])
        excl = s["not_linked"][0]
        self.assertIn("'length' appears in its decision, which is not a link", excl["word_in_text"])
        self.assertIn("none of the 1 source line(s) its judgements cite declares or uses length", excl["why"])
        self.assertIn("cannot be tied to a symbol; its history is left as recorded", s["no_verifiable_link"][0]["why"])
        self.assertEqual({p: p.read_bytes() for p in files}, files)          # read only

    def test_use_is_resolved_by_scope_and_a_comment_is_not_a_use(self):
        j, _, _ = self.judged("j-uses", "Last", "UNEXPECTED", [5, 6, 8])
        self.record("alpha", j)
        d = self.decide("neutralité du refactor", "no value may change", ["j-uses"])
        links = self.listing()["decisions"][0]["symbol"]["links"]
        by_line = {(l["line"], l["run_role"]): l for l in links}
        self.assertEqual(by_line[(5, "result")]["declaration"], {"kind": "parameter", "function": "f", "line": 4})
        self.assertIn("parameter of the enclosing function f shadows", by_line[(5, "result")]["resolved_by"])
        self.assertEqual(by_line[(6, "result")]["declaration"]["line"], 3)
        self.assertNotIn((8, "result"), by_line)                             # `// length here is a comment`
        self.assertIn("its declaration: parameter of f at line 4", by_line[(5, "result")]["why"])

    def test_homonym_declarations_that_cannot_be_told_apart_are_ambiguous(self):
        j, _, _ = self.judged("j-h", "Plot", "UNEXPECTED", [7], ref_src=HOMONYM, res_src=HOMONYM.replace("= 2", "= 3"))
        self.record("alpha", j)
        d = self.decide("x", "y", ["j-h"])
        r = self.listing()
        self.assertEqual(r["symbol"]["ambiguous"], [d])
        l = r["decisions"][0]["symbol"]["links"][0]
        self.assertEqual((l["how"], [x["line"] for x in l["declarations"]]), ("ambiguous", [4, 6]))
        self.assertIn("several declarations of length; which one line 7 refers to is not established", l["why"])

    def test_missing_run_makes_the_link_not_verifiable_now(self):
        j, ref, _ = self.judged("j-last", "Last", "UNEXPECTED", [3])
        self.record("alpha", j)
        d = self.decide("neutralité du refactor", "no value may change", ["j-last"])
        shutil.rmtree(ref["run_dir"])
        s = self.listing()["symbol"]
        self.assertEqual([x["id"] for x in s["not_verifiable_now"]], [d])
        self.assertIn("not verifiable now: the reference run is missing", s["not_verifiable_now"][0]["not_verifiable"][0]["why"])
        self.assertEqual(s["not_verifiable_now"][0]["status"]["status"], "in force")
        self.assertIsNotNone(s["none_found"]); self.assertIn("could not be checked", s["none_found"])

    def test_none_found_states_its_scope_and_bad_identifier_refused(self):
        self.setup_three()
        s = self.listing("buf")["symbol"]
        self.assertEqual(s["linked"], [])
        self.assertIn("no decision of alpha is tied to buf by a verifiable source line; 1 decision(s) could not be checked", s["none_found"])
        self.assertIn("the decisions of alpha only", s["scope"])
        self.assertFalse(self.listing("not an identifier")["ok"])

    def test_other_product_is_not_read(self):
        self.setup_three()
        s = self.new_run("vault", "s1", SRC_20)
        self.record("vault", self.entry("vault", s, s, jid="vault-j"))
        (self.root / "scripts/vault/DECISIONS.md").write_text("length vault private decision")
        opened, real = [], Path.open
        def spy(p, *a, **k):
            opened.append(str(Path(p).resolve())); return real(p, *a, **k)
        with mock.patch.object(Path, "open", spy):
            r = self.listing()
        self.assertEqual(self.vault_files(opened), [])
        self.assertFalse([o for o in opened if o.endswith("scripts/vault/DECISIONS.md")])
        self.assertNotIn("vault", json.dumps(r))


if __name__ == "__main__":
    unittest.main()
