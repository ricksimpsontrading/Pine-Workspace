# SPDX-License-Identifier: Apache-2.0
"""F1: `local-test judgements [--slug <product>]` reads the judgements of ONE product from its own files: the
historical judgement as recorded, its place in the history, and what can be checked now (presence and
integrity of each run, agreement of its engine with the recorded calibration reference). References leading
out of the product are never read nor shown. Reading writes nothing and starts no process."""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import judgement, live, local_test
from tools.tests import helpers
from tools.tests.test_adaptive_loop import make_run

ROOT = Path(__file__).resolve().parents[2]
CAL = json.loads((ROOT / judgement.CALIBRATION).read_text())
ENV = CAL["environment"]
REF_SRC, RES_SRC = "//@version=6\nindicator(\"A\")\nplot(close)\n", "//@version=6\nindicator(\"A\")\nplot(open)\n"


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


def engine(d, **fields):
    """Give a fixture run the engine identity of the recorded calibration reference (or the fields given)."""
    rep = json.loads((d / "run.json").read_text())
    rep.update({k: ENV[k] for k in judgement.ENGINE_FIELDS}); rep.update(fields)
    (d / "run.json").write_text(json.dumps(rep, indent=1))


class ProductJudgements(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws f1 "))
        self.root = helpers.make_workspace(str(self.tmp))
        helpers.make_product_v2(self.root, slug="alpha", profile="FREE")
        helpers.make_product_v2(self.root, slug="vault", profile="PRIVATE")
        (self.root / judgement.CALIBRATION).parent.mkdir(parents=True)
        shutil.copy(ROOT / judgement.CALIBRATION, self.root / judgement.CALIBRATION)
        self.session("vault")                                       # the active session is on the PRIVATE product

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def session(self, slug):
        wd = live.work_dir(self.root, slug); wd.mkdir(parents=True, exist_ok=True)
        (wd / "W.pine").write_text(RES_SRC)
        (self.root / live.SESSION).write_text(json.dumps({"slug": slug, "work_source": str(wd / "W.pine"), "token": "t"}))

    def new_run(self, slug, name, src):
        d = make_run(self.root / local_test.RUNTIME / slug / name, "pexec-%s-%s" % (slug, name), src=src)
        engine(d)
        return {"run_id": "pexec-%s-%s" % (slug, name), "revision_sha256": sha(src), "run_dir": str(d)}

    def record(self, slug, *entries):
        wd = live.work_dir(self.root, slug); wd.mkdir(parents=True, exist_ok=True)
        (wd / judgement.FILE).write_text(json.dumps({"schema": judgement.SCHEMA, "judgements": list(entries)}))
        return (wd / judgement.FILE).read_bytes()

    def entry(self, slug, ref, res, jid="j1", output="Last", verdict="UNEXPECTED", **extra):
        e = {"id": jid, "judged_at": "2026-11-28T09:54:09Z", "output": output, "verdict": verdict,
             "because": "announced neutral, the length changed", "revision_sha256": res["revision_sha256"],
             "work_source": str(live.work_dir(self.root, slug) / "W.pine"),
             "expectation": {"revision_sha256": res["revision_sha256"], "declared_at": "2026-11-28T09:53:17Z",
                             "change": [], "unchanged": ["values"], "may_change": ["values"], "note": "neutral",
                             "impact_reference": dict(ref), "for_output": {"status": "may-change", "facet": "values"},
                             "declared_by_holder": {"change": [], "unchanged": ["values"]}},
             "runs": {"reference": ref, "result": res}, "facts": {"measured": True, "changed": True, "observed": "changed"},
             "against": {"announced_unchanged": ["values"], "intended_to_change": [], "impact_may_change": ["values"]},
             "next_check_at_judgement": {"kind": "read-bar", "reason": "Last differs", "series": "Last", "bar": 9},
             "missing_at_judgement": []}
        e.update(extra)
        return e

    def read(self, slug=None):
        """The answer as the CLI gives it to Claude Code, with every process start forbidden."""
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")), \
                mock.patch.object(os, "system", side_effect=AssertionError("no process may start")):
            return json.loads(json.dumps(judgement.judgements(self.root, slug=slug)))

    def read_spied(self, slug):
        """read(), recording every file opened (the product scan reads every manifest under scripts/, as any
        PWS command does; the test checks that no run or judgement file of the other product is opened)."""
        opened, real = [], Path.open
        def spy(p, *a, **k):
            opened.append(str(Path(p).resolve())); return real(p, *a, **k)
        with mock.patch.object(Path, "open", spy):
            return self.read(slug), opened

    def vault_files(self, opened):
        rt = str((self.root / local_test.RUNTIME).resolve())
        return [p for p in opened if p.startswith(rt) and ("/vault/" in p[len(rt):] or p[len(rt):].startswith("/vault"))]

    def test_named_product_read_without_changing_the_active_session(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        raw = self.record("alpha", self.entry("alpha", ref, res))
        before = (self.root / live.SESSION).read_bytes()
        r = self.read("alpha")
        self.assertEqual((r["product"]["slug"], r["product"]["read_from"], r["product"]["status"]), ("alpha", "--slug", "REGISTERED"))
        self.assertEqual(r["active_session"], {"on_this_product": False, "unchanged_by_this_reading": True, "requested_revision": None})
        j = r["judgements"][0]
        self.assertEqual(set(j), {"id", "historical", "history", "check_now", "record_limits", "explanation_from_verified_runs",
                                  "basis_reading"})
        h = j["historical"]
        self.assertEqual((h["output"], h["verdict"], h["judged_at"], h["next_at_judgement"]["kind"]),
                         ("Last", "UNEXPECTED", "2026-11-28T09:54:09Z", "read-bar"))
        self.assertEqual(h["runs"]["reference"], {"run_id": ref["run_id"], "revision_sha256": ref["revision_sha256"],
                                                  "run_folder": ".claude/runtime/pine-local-test/alpha/r1"})
        self.assertEqual(j["history"]["position"], "latest recorded for this output, revision and expectation")
        self.assertNotIn("current", json.dumps(j["history"]))
        for role in ("reference", "result"):
            c = j["check_now"][role]
            self.assertEqual(c["state"], "present, consistent with its record")
            self.assertEqual(set(c["checks"].values()) - {"consistent", "as recorded"}, set())
            self.assertEqual(c["engine"]["agreement"], "matches the recorded calibration reference")
        self.assertIn("neither a check of today's installation nor a new computation", r["calibration_note"])
        self.assertIn("recomputes nothing", j["check_now"]["remains_verifiable"][-1])
        self.assertEqual((self.root / live.SESSION).read_bytes(), before)
        self.assertEqual((live.work_dir(self.root, "alpha") / judgement.FILE).read_bytes(), raw)

    def test_without_slug_the_active_product_is_named_even_when_empty(self):
        r = self.read()
        self.assertEqual((r["product"]["slug"], r["product"]["read_from"], r["judgements"]), ("vault", "active session", []))
        self.assertEqual(r["no_judgement"], "no judgement is recorded for vault")
        self.assertTrue(r["active_session"]["on_this_product"])

    def test_unknown_identifier_is_not_a_product_without_judgement(self):
        r = self.read("nope")
        self.assertFalse(r["ok"]); self.assertEqual(r["product"]["status"], "unknown")
        self.assertIn("unknown product identifier 'nope'", r["reason"])
        self.assertNotIn("alpha", json.dumps(r)); self.assertNotIn("vault", json.dumps(r))
        e = self.read("alpha")
        self.assertTrue(e["ok"]); self.assertEqual((e["judgements"], e["no_judgement"]), ([], "no judgement is recorded for alpha"))
        for bad in ("../vault", "alpha/../vault", "work"):
            self.assertFalse(self.read(bad)["ok"])

    def test_replaced_judgement(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        first = self.entry("alpha", ref, res, jid="j1", verdict="UNRESOLVED", superseded_by="j2")
        self.record("alpha", first, self.entry("alpha", ref, res, jid="j2"))
        a, b = self.read("alpha")["judgements"]
        self.assertEqual((a["history"]["position"], a["history"]["replaced_by"]["id"], a["history"]["replaced_by"]["verdict"]),
                         ("replaced", "j2", "UNEXPECTED"))
        self.assertEqual(a["historical"]["verdict"], "UNRESOLVED")              # kept as recorded
        self.assertEqual((b["history"]["position"], b["history"]["replaces"]), ("latest recorded for this output, revision and expectation", ["j1"]))

    def test_old_replacement_between_two_distinct_declarations(self):
        """A replacement link recorded between judgements of two distinct expectation declarations stays readable both
        ways; the reading shows the two dates, says the link does not show they were identical, attributes no rule."""
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        a = self.entry("alpha", ref, res, jid="old-a", verdict="UNEXPECTED", superseded_by="old-b")
        b = self.entry("alpha", ref, res, jid="old-b", verdict="EXPECTED")
        b["expectation"] = dict(b["expectation"], declared_at="2026-11-27T10:00:00Z", change=["values"], unchanged=[])
        raw = self.record("alpha", a, b)
        x, y = self.read("alpha")["judgements"]
        self.assertEqual((x["history"]["position"], x["history"]["replaced_by"]["id"], y["history"]["replaces"]), ("replaced", "old-b", ["old-a"]))
        self.assertEqual(y["history"]["position"], "latest recorded for this output and revision; the replacement it records "
                                                   "does not establish the same expectation (see links)")
        for link in (x["history"]["links"][0], y["history"]["links"][0]):
            self.assertEqual((link["replaced"], link["by"], link["same_expectation"]), ("old-a", "old-b", "not established"))
            self.assertEqual(link["declarations"], {"replaced": "2026-11-28T09:53:17Z", "by": "2026-11-27T10:00:00Z"})
            self.assertIn("the dates tell two declarations apart, not their content; the recorded link does not show that "
                          "they were identical", link["note"])
            self.assertEqual(link["recorded_fields"], "the recorded fields differ: change, unchanged")
        self.assertNotIn("rule", json.dumps([x["history"], y["history"]]))           # no rule attributed to the link
        self.assertEqual((live.work_dir(self.root, "alpha") / judgement.FILE).read_bytes(), raw)

    def test_expectation_absent_or_undated_is_said_as_such(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        c = self.entry("alpha", ref, res, jid="no-exp", output="Size", verdict="EXPECTED"); del c["expectation"]
        d = self.entry("alpha", ref, res, jid="no-date", output="Upper", verdict="EXPECTED"); del d["expectation"]["declared_at"]
        e = self.entry("alpha", ref, res, jid="old-c", output="Size", verdict="UNRESOLVED", superseded_by="no-exp")
        raw = self.record("alpha", e, c, d)
        rows = {r["id"]: r["history"] for r in self.read("alpha")["judgements"]}
        self.assertEqual(rows["no-exp"]["position"], "latest recorded for this output and revision; expectation absent from the record")
        self.assertEqual(rows["no-date"]["position"], "latest recorded for this output and revision; declaration date unavailable")
        self.assertEqual((rows["no-exp"]["for"]["expectation"], rows["no-date"]["for"]["expectation"]),
                         ("expectation absent from the record", "declaration date unavailable"))
        self.assertIn("expectation absent from the record of judgement no-exp: the recorded link does not show that the two "
                      "judgements were made against the same expectation", rows["old-c"]["links"][0]["note"])
        self.assertEqual((rows["old-c"]["position"], rows["no-exp"]["replaces"]), ("replaced", ["old-c"]))
        for h in rows.values():
            if h["position"] != "replaced":
                self.assertNotIn("and expectation", h["position"])
        self.assertEqual((live.work_dir(self.root, "alpha") / judgement.FILE).read_bytes(), raw)

    def test_modern_replacement_link_establishes_the_same_declaration(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        self.record("alpha", self.entry("alpha", ref, res, jid="m1", superseded_by="m2"), self.entry("alpha", ref, res, jid="m2"))
        x, y = self.read("alpha")["judgements"]
        self.assertEqual(y["history"]["position"], "latest recorded for this output, revision and expectation")
        self.assertEqual(y["history"]["links"][0]["same_expectation"], "established: the same declaration (2026-11-28T09:53:17Z)")

    def test_missing_and_changed_runs(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        self.record("alpha", self.entry("alpha", ref, res))
        shutil.rmtree(ref["run_dir"])
        rep = json.loads((Path(res["run_dir"]) / "run.json").read_text())
        rep["normalized"]["plots"]["RSI"][3]["v"] = 99.0
        (Path(res["run_dir"]) / "run.json").write_text(json.dumps(rep))
        c = self.read("alpha")["judgements"][0]["check_now"]
        self.assertEqual(c["reference"]["state"], "missing")
        self.assertEqual(c["result"]["state"], "changed: normalized_payload")
        self.assertIn("reference run: missing (no run folder at .claude/runtime/pine-local-test/alpha/r1): only the judgement as "
                      "recorded remains", c["remains_verifiable"][0])
        self.assertIn("result run: no longer matches its record (normalized_payload)", c["remains_verifiable"][1])

    def test_engine_differs_or_indeterminable_and_stale_calibration(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        engine(Path(ref["run_dir"]), executor_fingerprint="c" * 64)
        engine(Path(res["run_dir"]), pinets_version=None)
        self.record("alpha", self.entry("alpha", ref, res))
        c = self.read("alpha")["judgements"][0]["check_now"]
        self.assertEqual(c["reference"]["engine"]["agreement"], "differs from the recorded calibration reference")
        self.assertEqual(c["reference"]["engine"]["fields"]["executor_fingerprint"],
                         {"run": "c" * 12, "reference": ENV["executor_fingerprint"][:12]})
        self.assertEqual(c["result"]["engine"], {"agreement": "indeterminable", "run": c["result"]["engine"]["run"],
                                                 "why": "the run report does not record pinets_version"})
        cal = copy.deepcopy(CAL); first = sorted(cal["capabilities"])[0]
        cal["capabilities"][first]["calibration_status"] = "STALE"
        (self.root / judgement.CALIBRATION).write_text(json.dumps(cal))
        engine(Path(res["run_dir"]))
        c = self.read("alpha")["judgements"][0]["check_now"]
        self.assertEqual(c["result"]["engine"]["calibration_not_current"], [first])
        self.assertIn("capabilities not CURRENT in that calibration: %s — for them the calibrated behaviour is not "
                      "established, only the run's presence and integrity" % first, c["remains_verifiable"][1])
        (self.root / judgement.CALIBRATION).unlink()
        e = self.read("alpha")["judgements"][0]["check_now"]["result"]["engine"]
        self.assertEqual(e["agreement"], "indeterminable"); self.assertIn("no readable calibration reference", e["why"])

    def test_old_record_limits_from_the_fields_present(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        old = self.entry("alpha", ref, res, against={"announced_unchanged": ["values"], "intended_to_change": ["values"]},
                         next_check_at_judgement={"kind": "none", "reason": "as the impact allows", "series": None, "bar": None})
        del old["expectation"]["declared_by_holder"]
        raw = self.record("alpha", old)
        j = self.read("alpha")["judgements"][0]
        self.assertEqual((j["historical"]["verdict"], j["historical"]["next_at_judgement"]["kind"]), ("UNEXPECTED", "none"))
        self.assertEqual(j["historical"]["against"]["intended_to_change"], ["values"])          # not re-derived
        self.assertIn("against.intended_to_change (values) may hold either, and which one is not recorded", j["record_limits"][0])
        self.assertIn("the holder's declaration is not kept apart from the impact suggestion", j["record_limits"][1])
        self.assertEqual((live.work_dir(self.root, "alpha") / judgement.FILE).read_bytes(), raw)
        plain = self.entry("alpha", ref, res, against={"announced_unchanged": ["values"], "intended_to_change": []})
        plain["expectation"].update(may_change=None, impact_reference=None, for_output=None); del plain["expectation"]["declared_by_holder"]
        self.record("alpha", plain)
        self.assertEqual(self.read("alpha")["judgements"][0]["record_limits"],
                         ["the judgement does not record the engine: check_now reads it from the run reports",
                          "recorded without a structured basis (before F2, or a run outside the product): none is attributed "
                          "to it; its free-text reason stays on disk"])

    def test_a_recorded_path_into_the_private_product_is_not_read_nor_shown(self):
        secret = self.new_run("vault", "pexec-secret-run", REF_SRC)
        (Path(secret["run_dir"]) / "SECRET.txt").write_text("vault private content")
        res = self.new_run("alpha", "r2", RES_SRC)
        e = self.entry("alpha", secret, res)
        e["next_check_at_judgement"]["reason"] = "Last differs between %s and %s" % (secret["run_id"], res["run_id"])
        self.record("alpha", e)
        r, opened = self.read_spied("alpha")
        text = json.dumps(r)
        for leak in ("vault", "pexec-secret-run", secret["run_dir"], "private content"):
            self.assertNotIn(leak, text)
        self.assertNotIn(secret["revision_sha256"], text) if secret["revision_sha256"] != res["revision_sha256"] else None
        j = r["judgements"][0]
        self.assertEqual(j["historical"]["runs"]["reference"], {"run": judgement.OUTSIDE})
        self.assertEqual(j["historical"]["expectation"]["impact_reference"], {"run": judgement.OUTSIDE})
        self.assertEqual(j["check_now"]["reference"]["state"], judgement.OUTSIDE)
        self.assertEqual(j["historical"]["next_at_judgement"]["reason"]["withheld"], judgement.DERIVED_OUTSIDE)
        self.assertEqual(j["historical"]["facts"]["withheld"], judgement.DERIVED_OUTSIDE)
        self.assertEqual((j["historical"]["verdict"], j["historical"]["next_at_judgement"]["kind"]), ("UNEXPECTED", "read-bar"))
        self.assertFalse(j["explanation_from_verified_runs"]["rebuilt"])
        self.assertEqual(self.vault_files(opened), [])

    def test_free_text_reason_is_not_returned_even_when_every_run_is_valid(self):
        """Regression (F1 review): alpha's own runs, but Claude Code's reason and the request note name the PRIVATE
        product and a fictitious private detail; the answer Claude Code receives carries none of it."""
        ref = self.new_run("alpha", "r1", REF_SRC)
        d = make_run(self.root / local_test.RUNTIME / "alpha" / "r2", "pexec-alpha-r2", src=RES_SRC,
                     vals=[None] * 5 + [60.0 + i for i in range(25)]); engine(d)
        res = {"run_id": "pexec-alpha-r2", "revision_sha256": sha(RES_SRC), "run_dir": str(d)}
        secret = "comme pour vault, seuil confidentiel 0,7314 du client Martel"
        e = self.entry("alpha", ref, res, output="RSI", because="UNEXPECTED: " + secret)
        e["expectation"]["note"] = "neutral; " + secret; e["against"]["request"] = "neutral; " + secret
        raw = self.record("alpha", e)
        r, opened = self.read_spied("alpha"); text = json.dumps(r, ensure_ascii=False)
        for leak in ("vault", "Martel", "0,7314", "confidentiel"):
            self.assertNotIn(leak, text)
        self.assertEqual(self.vault_files(opened), [])
        h = r["judgements"][0]["historical"]
        for field in (h["because"], h["expectation"]["note"], h["against"]["request"]):
            self.assertEqual((field["withheld"], field["recorded"]), (judgement.FREE_TEXT, True))
        self.assertEqual((h["output"], h["verdict"], h["revision_sha256"], h["facts"]), ("RSI", "UNEXPECTED", res["revision_sha256"], e["facts"]))
        x = r["judgements"][0]["explanation_from_verified_runs"]
        self.assertTrue(x["rebuilt"])
        self.assertEqual(x["observed"], "changed on 25 of the 25 bars defined in both runs, first divergence at bar 0 (a value "
                                        "in the reference run only); a value in the reference run only at bars 0-4; first "
                                        "difference between two defined values at bar 5")
        self.assertEqual(x["at_bars"], [{"bar": 0, "reference": 50.0, "result": None}, {"bar": 5, "reference": 52.5, "result": 60.0}])
        self.assertIn("RSI UNEXPECTED (Claude Code's verdict, as recorded)", x["sentence"])
        self.assertIn("the holder declared values unchanged", x["sentence"])
        self.assertEqual((live.work_dir(self.root, "alpha") / judgement.FILE).read_bytes(), raw)     # original kept on disk

    def test_no_explanation_is_rebuilt_from_a_missing_or_changed_run(self):
        ref, res = self.new_run("alpha", "r1", REF_SRC), self.new_run("alpha", "r2", RES_SRC)
        self.record("alpha", self.entry("alpha", ref, res, output="RSI"))
        self.assertTrue(self.read("alpha")["judgements"][0]["explanation_from_verified_runs"]["rebuilt"])
        shutil.rmtree(ref["run_dir"])
        x = self.read("alpha")["judgements"][0]["explanation_from_verified_runs"]
        self.assertEqual(x, {"rebuilt": False, "why": "the reference run is missing: no explanation is rebuilt from it"})

    def test_a_symbolic_link_into_the_private_product_is_not_followed(self):
        secret = self.new_run("vault", "pexec-secret-run", REF_SRC)
        res = self.new_run("alpha", "r2", RES_SRC)
        link = self.root / local_test.RUNTIME / "alpha" / "r1"
        os.symlink(secret["run_dir"], link)
        ref = {"run_id": secret["run_id"], "revision_sha256": secret["revision_sha256"], "run_dir": str(link)}
        self.record("alpha", self.entry("alpha", ref, res))
        r, opened = self.read_spied("alpha"); text = json.dumps(r)
        self.assertEqual(self.vault_files(opened), [])
        for leak in ("vault", "pexec-secret-run"):
            self.assertNotIn(leak, text)
        j = r["judgements"][0]
        self.assertEqual(j["check_now"]["reference"]["state"], judgement.OUTSIDE)
        self.assertEqual(j["historical"]["runs"]["reference"], {"run": judgement.OUTSIDE})
        self.assertEqual(j["check_now"]["result"]["state"], "present, consistent with its record")
        # a judgements file that is a link to the other product's file is not read either
        wd = live.work_dir(self.root, "alpha"); (wd / judgement.FILE).unlink()
        self.record("vault", self.entry("vault", secret, secret))
        os.symlink(live.work_dir(self.root, "vault") / judgement.FILE, wd / judgement.FILE)
        r, opened = self.read_spied("alpha")
        self.assertEqual(self.vault_files(opened), [])
        self.assertFalse(r["ok"]); self.assertIn("leads out of the product: it is not read", r["reason"])
        self.assertNotIn("pexec-secret-run", json.dumps(r))

    def test_a_product_folder_that_is_a_link_to_the_other_product(self):
        secret = self.new_run("vault", "s1", REF_SRC)
        self.record("vault", self.entry("vault", secret, secret))
        shutil.rmtree(live.work_dir(self.root, "alpha"), ignore_errors=True)
        os.symlink(live.work_dir(self.root, "vault"), live.work_dir(self.root, "alpha"))
        r, opened = self.read_spied("alpha")
        self.assertEqual(self.vault_files(opened), [])
        self.assertFalse(r["ok"]); self.assertNotIn("pexec-vault", json.dumps(r))


if __name__ == "__main__":
    unittest.main()
