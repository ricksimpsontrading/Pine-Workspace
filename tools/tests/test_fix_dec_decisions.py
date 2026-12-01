# SPDX-License-Identifier: Apache-2.0
"""Decisions: function scope of a symbol, superseded and unavailable evidence at proposal and reading, cited lines
aligned between revisions, and an append that cannot leave DECISIONS.md truncated in silence. Fixtures only."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import core, decisions, judgement, judgement_basis
from tools.tests import test_product_judgements as TPJ

SCOPED = '''//@version=6
indicator("t")
len = input.int(14, "Length")
f(src) =>
    len = 5
    ta.sma(src, len)
plot(f(close), "A")
g() =>
    v = close
    v
x = 1.0
if close > open
    x := 2.0
plot(x, "X")
k() =>
    w = len * 2
    len = 3
    w + len
plot(len, "L")
'''


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


class FunctionScope(unittest.TestCase):
    def test_a_local_declaration_is_resolved_in_its_function(self):
        self.assertEqual(decisions._line_symbol(SCOPED, 5, "len"),
                         {"how": "declares", "declaration": {"kind": "local variable", "function": "f", "line": 5}})
        u = decisions._line_symbol(SCOPED, 6, "len")
        self.assertEqual((u["how"], u["declaration"]), ("uses", {"kind": "local variable", "function": "f", "line": 5}))
        self.assertIn("local declaration of len in f", u["resolved_by"])
        self.assertEqual(decisions._line_symbol(SCOPED, 3, "len")["how"], "declares")
        self.assertEqual(decisions._line_symbol(SCOPED, 19, "len")["declaration"]["line"], 3)     # global use
        self.assertEqual(decisions._line_symbol(SCOPED, 9, "v")["how"], "declares")
        self.assertEqual(decisions._line_symbol(SCOPED, 10, "v")["declaration"], {"kind": "local variable", "function": "g", "line": 9})

    def test_a_loop_variable_is_local_to_its_loop(self):
        src = ('//@version=6\nindicator("t")\ni = 3\nf() =>\n    s = 0.0\n    for [i, v] in array.from(1, 2)\n'
               '        s += v * i\n    s\nplot(f() + i)\n')
        self.assertEqual(decisions._line_symbol(src, 6, "i")["declaration"], {"kind": "local variable", "function": "f", "line": 6})
        self.assertEqual(decisions._line_symbol(src, 7, "i")["declaration"], {"kind": "local variable", "function": "f", "line": 6})
        self.assertEqual(decisions._line_symbol(src, 9, "i")["declaration"]["line"], 3)

    def test_a_use_before_a_local_homonym_is_ambiguous(self):
        r = decisions._line_symbol(SCOPED, 16, "len")
        self.assertEqual(r["how"], "ambiguous")
        self.assertIn("local declaration of len in k at line 17", r["why"])

    def test_a_local_only_symbol_is_a_symbol_of_the_script(self):
        tmp = Path(tempfile.mkdtemp(prefix="pws scope "))
        try:
            (tmp / "s.pine").write_text(SCOPED)
            r = decisions._in_source_now(tmp, {"source": "s.pine", "slug": "t"}, "v")
            self.assertEqual(r["state"], "present")
            self.assertEqual([(x["line"], x["how"]) for x in r["lines"]], [(9, "declares"), (10, "uses")])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class Evidence(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session,
        TPJ.ProductJudgements.new_run, TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry)

    def cli(self, fn, *a, **k):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")):
            return json.loads(json.dumps(fn(self.root, *a, **k)))

    def propose(self, **k):
        return self.cli(decisions.propose, "alpha", **dict({"subject": "length", "decision": "keep", "rationale": "r"}, **k))

    def dfile(self):
        return self.root / "scripts" / "alpha" / decisions.FILE

    def two(self, superseded=False):
        ref, res = self.new_run("alpha", "r1", TPJ.REF_SRC), self.new_run("alpha", "r2", TPJ.RES_SRC)
        j1 = self.entry("alpha", ref, res, jid="j1", verdict="EXPECTED", **({"superseded_by": "j2"} if superseded else {}))
        j2 = self.entry("alpha", ref, res, jid="j2", verdict="UNEXPECTED", judged_at="2026-11-29T09:00:00Z")
        self.record("alpha", j1, j2)
        return ref, res

    def test_a_superseded_judgement_is_named_at_proposal_and_at_reading(self):
        self.two(superseded=True)
        p = self.propose(evidence=["j1"])
        self.assertTrue(p["ok"], p)
        self.assertIn("judgement j1 is superseded by judgement j2", " ".join(p["warnings"]))
        self.assertEqual(p["proposal"]["evidence_now"][0]["superseded_by"], "j2")
        self.cli(decisions.record, "alpha", p["token"])
        d = self.cli(decisions.listing, "alpha")["decisions"][0]
        self.assertIn("rests on judgement j1: Last EXPECTED on revision", d["reading"])
        self.assertIn("superseded by judgement j2", d["reading"])

    def test_unavailable_evidence_is_shown_in_the_proposal_and_recorded_with_its_state(self):
        ref, _ = self.two()
        shutil.rmtree(ref["run_dir"])
        p = self.propose(evidence=["j1"])
        self.assertTrue(p["ok"], p)
        x = p["proposal"]["evidence_now"][0]
        self.assertEqual((x["judgement"], x["available"]), ("j1", False))
        self.assertIn("judgement j1: evidence unavailable: the reference run is missing", " ".join(p["warnings"]))
        self.assertIn("evidence unavailable: the reference run is missing", p["would_append"])
        r = self.cli(decisions.record, "alpha", p["token"])
        self.assertTrue(r["recorded"], r)
        self.assertFalse(r["records"][0]["evidence"][0]["at_proposal"]["available"])

    def test_evidence_that_changed_after_the_proposal_is_not_recorded(self):
        ref, _ = self.two()
        p = self.propose(evidence=["j1"])
        self.assertEqual(p["warnings"], [])
        shutil.rmtree(ref["run_dir"])
        r = self.cli(decisions.record, "alpha", p["token"])
        self.assertFalse(r["recorded"])
        self.assertIn("the evidence of judgement j1 changed since the proposal", r["refused"])
        self.assertFalse(self.dfile().exists())

    def test_cited_line_is_read_at_its_counterpart_in_the_reference_revision(self):
        a = '//@version=6\nindicator("A")\nlen = input.int(14)\nplot(ta.sma(close, len), "Last")\n'
        b = '//@version=6\nindicator("A")\n// a comment line inserted\nlen = input.int(14)\nplot(ta.sma(close, len), "Last")\n'
        ref, res = self.new_run("alpha", "r1", a), self.new_run("alpha", "r2", b)
        basis = {"schema": judgement_basis.SCHEMA, "output": "Last", "verdict": "UNEXPECTED", "verdict_chosen_by": "Claude Code",
                 "runs": {"reference": ref["run_id"], "result": res["run_id"]},
                 "revisions": {"reference": ref["revision_sha256"], "result": res["revision_sha256"]},
                 "expectation": {"output": "Last", "facet": "values", "declared_by_holder": "unchanged",
                                 "holder_declaration_recorded": True, "recorded_unchanged": ["values"], "recorded_change": [],
                                 "impact": {"status": "may-change"}},
                 "evidence": [{"kind": "line", "line": 4, "reference_line": 3, "in_reference": True, "in_result": True,
                               "changed_between_revisions": False, "reference_sha256": sha("len = input.int(14)"),
                               "result_sha256": sha("len = input.int(14)")}], "missing_proof": []}
        self.record("alpha", self.entry("alpha", ref, res, jid="jl", basis=basis))
        p = self.propose(evidence=["jl"]); self.cli(decisions.record, "alpha", p["token"])
        d = self.cli(decisions.listing, "alpha", symbol="len")["decisions"][0]
        links = {l["run_role"]: l for l in d["symbol"]["links"]}
        self.assertEqual((links["result"]["how"], links["result"]["line"]), ("declares", 4))
        self.assertEqual((links["reference"]["how"], links["reference"]["line"]), ("declares", 3))
        self.assertIn("its counterpart, line 3, declares the symbol: `len = input.int(14)`", links["reference"]["why"])


class AppendIntegrity(unittest.TestCase):
    setUp, tearDown, session, new_run, record, entry = (
        TPJ.ProductJudgements.setUp, TPJ.ProductJudgements.tearDown, TPJ.ProductJudgements.session,
        TPJ.ProductJudgements.new_run, TPJ.ProductJudgements.record, TPJ.ProductJudgements.entry)

    def dfile(self):
        return self.root / "scripts" / "alpha" / decisions.FILE

    def one(self, subject="length"):
        p = decisions.propose(self.root, "alpha", subject=subject, decision="keep", rationale="r")
        return decisions.record(self.root, "alpha", p["token"])

    def test_a_truncated_file_reports_the_lost_entry(self):
        self.one(); self.one("colour")
        text = self.dfile().read_text()
        self.dfile().write_text(text[:text.rindex('"subject"')])                # D-002 cut in the middle of its block
        r = decisions.listing(self.root, "alpha")
        self.assertEqual(r["unreadable_entries"], ["D-002"])
        self.assertIn("D-002", decisions.propose(self.root, "alpha", subject="a", decision="b", rationale="c")["refused"])

    def test_the_append_is_atomic_and_a_failed_write_leaves_the_file_unchanged(self):
        self.one()
        before = self.dfile().read_bytes()
        p = decisions.propose(self.root, "alpha", subject="colour", decision="keep", rationale="r")
        with mock.patch.object(core, "atomic_write_text", side_effect=OSError("No space left on device")):
            r = decisions.record(self.root, "alpha", p["token"])
        self.assertFalse(r["recorded"]); self.assertIn("No space left on device", r["refused"])
        self.assertEqual(self.dfile().read_bytes(), before)
        self.assertTrue(decisions.record(self.root, "alpha", p["token"])["recorded"])      # the proposal is still pending

    def test_the_append_is_recounted_and_damage_reported(self):
        self.one()
        p = decisions.propose(self.root, "alpha", subject="colour", decision="keep", rationale="r")
        real = core.atomic_write_text
        with mock.patch.object(core, "atomic_write_text", lambda path, text: real(path, text[:-40])):
            r = decisions.record(self.root, "alpha", p["token"])
        self.assertFalse(r["ok"])
        self.assertIn("D-002", r["damage"])


if __name__ == "__main__":
    unittest.main()
