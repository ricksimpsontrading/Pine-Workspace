# SPDX-License-Identifier: Apache-2.0
"""Local-test experiments: a recorded conclusion that no longer matches its reports or its archive says so; an
interrupted archive is completed on resume; a stale or foreign `run.lock` neither refuses nor crashes a run; an
attempt folder left by an interruption does not block the experiment. The engine is the Python stand-in of the
experiment tests (no PineTS, no Node)."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import annex_reader, core, experiment as X, prefix_replay as R
from tools.tests import test_experiment as TE, test_experiment_two_closes as TC, test_prefix_replay as TP


class _TwoClosesBase(unittest.TestCase):
    """The two-closes fixture (G1 recorded, reused references) without re-running its own tests."""
    setUp = TC.TwoCloses.setUp
    tearDown = TC.TwoCloses.tearDown

    def campaign(self, lang="en"):
        r = X.plan(self.root, "two-closes", lang)
        self.assertTrue(r["ok"], r)
        out = X.run(self.root, "two-closes", confirm=r["token"], lang=lang)
        self.assertIsNone(out["stopped"])
        return r, Path(r["experiment_dir"])

    def alter_reserved_report(self, d):
        """A well-formed reserved report with other values (its bytes differ from the recorded ones)."""
        rj = d / "cells" / "S1-R301__variant" / "a1" / "run.json"
        rep = json.loads(rj.read_text())
        k = next(iter(rep["normalized"]["plots"]))
        for pt in rep["normalized"]["plots"][k][100:200]:
            pt["v"] = -pt["v"] if isinstance(pt["v"], (int, float)) else pt["v"]
        rep["normalized_payload_sha256"] = annex_reader.payload_sha256(rep["normalized"])
        rj.write_text(json.dumps(rep, indent=2) + "\n")


class RecordedConclusionNotVerifiedNow(_TwoClosesBase):
    def test_a_result_whose_reports_still_match_is_verified_now(self):
        self.campaign()
        res = X.result(self.root, "two-closes", lang="en")
        self.assertTrue(res["reserved"]["matches_the_reports_now"])
        self.assertEqual(res["conclusion_basis"], "verified_now")
        self.assertEqual(res["hypotheses"]["status_basis"], "verified_now")
        self.assertEqual(res["hypotheses"]["range"]["status_basis"], "verified_now")
        self.assertTrue(res["summary"][0].startswith("Range hypothesis:"), res["summary"][0])

    def test_a_reserved_report_that_no_longer_matches_qualifies_the_conclusion(self):
        _, d = self.campaign()
        before = {lg: X.result(self.root, "two-closes", lang=lg) for lg in ("en", "fr")}
        self.alter_reserved_report(d)
        for lang, words in (("en", "not verified now"), ("fr", "non vérifiée maintenant")):
            res = X.result(self.root, "two-closes", lang=lang)
            self.assertFalse(res["reserved"]["matches_the_reports_now"])
            self.assertTrue(res["reserved"]["file_intact"])
            self.assertEqual(res["conclusion_basis"], "recorded_only")
            h = res["hypotheses"]
            self.assertEqual(h["status_basis"], "recorded_only")
            self.assertEqual(h["range"]["status_basis"], "recorded_only")
            self.assertEqual(h["trend"]["status_basis"], "recorded_only")
            # the recorded status is kept as recorded, and the status from the reports now is given beside it
            self.assertEqual(h["range"]["status"], before[lang]["hypotheses"]["range"]["status"])
            self.assertEqual(h["range"]["reserved_verdict_from_the_reports_now"], "insufficient_evidence")
            self.assertIn(words, res["summary"][0])
            self.assertIn("reserved" if lang == "en" else "réservé", res["summary"][0])
            self.assertIn("S1-R301", " ".join(res["summary"][:3]))
            # the recorded lines follow, unchanged
            self.assertEqual(res["summary"][-len(before[lang]["summary"]):], before[lang]["summary"])

    def test_an_archive_that_fails_its_check_qualifies_its_summary(self):
        _, d = self.campaign()
        ok = X.archived(self.root, "two-closes", d.name, "en")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["status_basis"], "verified_now")
        self.assertTrue(ok["summary"][0].startswith("Range hypothesis:"))
        a = self.root / ok["archive_dir"]
        f = a / "development-result.json"
        f.write_text(f.read_text() + " ")
        for lang, words in (("en", "not verified now"), ("fr", "non vérifiée maintenant")):
            bad = X.archived(self.root, "two-closes", d.name, lang)
            self.assertFalse(bad["ok"])
            self.assertIn("development-result.json differs from the manifest", bad["manifest"]["problems"])
            self.assertEqual(bad["status_basis"], "recorded_only")
            self.assertEqual(bad["hypotheses_status"]["status_basis"], "recorded_only")
            self.assertEqual(bad["hypotheses_status"]["range"]["status"], ok["hypotheses_status"]["range"]["status"])
            self.assertIn(words, bad["summary"][0])
            self.assertIn("development-result.json", bad["summary"][0])

    def test_archived_values_that_no_longer_give_the_measures_qualify_the_summary(self):
        _, d = self.campaign()
        ok = X.archived(self.root, "two-closes", d.name, "en")
        a = self.root / ok["archive_dir"]
        vf = a / "values" / "S1-101__variant.json"
        j = json.loads(vf.read_text()); j["values"][300] = -j["values"][300] or 1.0; vf.write_text(json.dumps(j))
        # the manifest rewritten to match: only the recomputation from the archived values can tell
        files = sorted(x for x in a.rglob("*") if x.is_file() and x.name != "MANIFEST.sha256")
        (a / "MANIFEST.sha256").write_text("".join("%s  %s\n" % (X._sha_file(x), x.relative_to(a)) for x in files))
        bad = X.archived(self.root, "two-closes", d.name, "en")
        self.assertFalse(bad["ok"]); self.assertFalse(bad["measures_follow_from_archived_values"])
        self.assertEqual(bad["manifest"]["problems"], [])
        self.assertEqual(bad["status_basis"], "recorded_only")
        self.assertIn("not verified now", bad["summary"][0])
        self.assertIn("S1-101", bad["summary"][0])

    def test_a_missing_archive_is_still_a_plain_refusal(self):
        self.campaign()
        r = X.archived(self.root, "two-closes", "20990101T000000Z-0000abcd", "en")
        self.assertFalse(r["ok"]); self.assertIn("no archive", r["error"])
        self.assertNotIn("summary", r)


class InterruptedArchive(_TwoClosesBase):
    def arc_base(self, d):
        return self.root / "docs" / "research" / "experiments" / "two-closes" / d.name

    def test_an_archive_interrupted_while_written_is_completed_on_resume(self):
        r = X.plan(self.root, "two-closes", "en")
        d = Path(r["experiment_dir"])
        real = X.summary_lines
        calls = {"n": 0}

        def interrupted_once(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt()
            return real(*a, **k)
        with mock.patch.object(X, "summary_lines", side_effect=interrupted_once):
            with self.assertRaises(KeyboardInterrupt):
                X.run(self.root, "two-closes", confirm=r["token"], lang="en")
        ev = X._events(d)
        self.assertTrue(any(e["event"] == "reserved_result_recorded" for e in ev))
        self.assertFalse(any(e["event"] == "archived" for e in ev))
        # nothing half-written is offered as the archive of this experiment
        self.assertFalse((self.arc_base(d) / "values").exists())
        self.assertFalse(X.archived(self.root, "two-closes", lang="en")["ok"])
        pending = X.result(self.root, "two-closes", lang="en")["archive"]
        self.assertTrue(pending["pending"]); self.assertIn("local-test experiment run", pending["complete_with"])
        n = len(self.eng.calls)
        out = X.run(self.root, "two-closes", lang="en")
        self.assertTrue(out["ok"]); self.assertEqual(out["new_pinets_attempts"], 0); self.assertEqual(len(self.eng.calls), n)
        ev = X._events(d)
        self.assertEqual(sum(e["event"] == "archived" for e in ev), 1)
        base = self.arc_base(d)
        self.assertTrue((base / "ARCHIVE.json").is_file()); self.assertTrue((base / "MANIFEST.sha256").is_file())
        a = X.archived(self.root, "two-closes", lang="en")
        self.assertTrue(a["ok"], a); self.assertEqual(a["experiment_id"], d.name)
        self.assertEqual(X.result(self.root, "two-closes", lang="en")["archive"]["dir"], str(base.relative_to(self.root)))
        self.assertFalse((base.parent / ".partial").exists())
        self.assertEqual([x.name for x in base.parent.iterdir()], [d.name])
        # a later run does not archive twice
        X.run(self.root, "two-closes", lang="en")
        self.assertEqual(sum(e["event"] == "archived" for e in X._events(d)), 1)

    def test_an_archive_written_but_not_recorded_in_the_ledger_is_recorded_on_resume(self):
        r = X.plan(self.root, "two-closes", "en")
        d = Path(r["experiment_dir"])
        real = X._append

        def lost_record(dd, event):
            if event.get("event") == "archived":
                raise KeyboardInterrupt()
            return real(dd, event)
        with mock.patch.object(X, "_append", side_effect=lost_record):
            with self.assertRaises(KeyboardInterrupt):
                X.run(self.root, "two-closes", confirm=r["token"], lang="en")
        base = self.arc_base(d)
        self.assertTrue((base / "MANIFEST.sha256").is_file())
        manifest = (base / "MANIFEST.sha256").read_bytes()
        out = X.run(self.root, "two-closes", lang="en")
        self.assertTrue(out["ok"])
        arc = [e for e in X._events(d) if e["event"] == "archived"]
        self.assertEqual(len(arc), 1)
        self.assertEqual(arc[0]["manifest_sha256"], X._sha_bytes(manifest))
        self.assertEqual((base / "MANIFEST.sha256").read_bytes(), manifest)     # the written archive is kept as is
        self.assertTrue(X.archived(self.root, "two-closes", d.name, "en")["ok"])

    def test_an_incomplete_archive_folder_is_set_aside_and_rebuilt(self):
        r = X.plan(self.root, "two-closes", "en")
        d = Path(r["experiment_dir"])
        with mock.patch.object(X, "archive", side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                X.run(self.root, "two-closes", confirm=r["token"], lang="en")
        base = self.arc_base(d)
        (base / "values").mkdir(parents=True)                       # what an earlier, non-atomic writer could leave
        (base / "values" / "S0-7__variant.json").write_text("{}\n")
        self.assertEqual(X.archived(self.root, "two-closes", lang="en")["incomplete_archives"], [d.name])
        X.run(self.root, "two-closes", lang="en")
        self.assertTrue(X.archived(self.root, "two-closes", d.name, "en")["ok"])
        arc = next(e for e in X._events(d) if e["event"] == "archived")
        kept = self.root / arc["incomplete_set_aside"]
        self.assertEqual((kept / "values" / "S0-7__variant.json").read_text(), "{}\n")
        self.assertNotEqual(kept.parent, base.parent)
        self.assertEqual([x.parent.name for x in base.parent.glob("*/ARCHIVE.json")], [d.name])
        self.assertEqual([x["experiment_id"] for x in X.catalogue(self.root, "en")["archives"]], [d.name])


class _ExperimentBase(unittest.TestCase):
    setUp = TE.Experiment.setUp
    tearDown = TE.Experiment.tearDown


class RunLock(_ExperimentBase):
    def check_runs_despite(self, content):
        r = X.plan(self.root, "ema-spread", "en")
        d = Path(r["experiment_dir"])
        (d / "run.lock").write_text(content)
        out = X.run(self.root, "ema-spread", confirm=r["token"], max_runs=1)
        self.assertTrue(out["ok"], out); self.assertEqual(out["new_pinets_attempts"], 1)
        out = X.run(self.root, "ema-spread", max_runs=1)
        self.assertTrue(out["ok"], out); self.assertEqual(out["new_pinets_attempts"], 1)

    def test_an_empty_lock_file_does_not_refuse_the_run(self):
        self.check_runs_despite("")

    def test_a_lock_naming_a_process_of_another_user_does_not_crash_the_run(self):
        real_kill = os.kill

        def other_user(pid, sig):
            if pid == 424242:
                raise PermissionError(1, "Operation not permitted")
            return real_kill(pid, sig)
        with mock.patch.object(os, "kill", side_effect=other_user):
            self.check_runs_despite("424242")

    def test_a_lock_naming_a_reused_pid_does_not_refuse_the_run(self):
        self.check_runs_despite(str(os.getppid()))            # a living process that runs no experiment

    def test_a_run_in_progress_is_still_refused(self):
        r = X.plan(self.root, "ema-spread", "en")
        d = Path(r["experiment_dir"])
        with core.file_lock(d / "run.lock", timeout=0):
            with self.assertRaises(ValueError) as cm:
                X.run(self.root, "ema-spread", confirm=r["token"])
        self.assertIn("in progress", str(cm.exception))
        self.assertEqual(self.eng.calls, [])
        self.assertTrue(X.run(self.root, "ema-spread", confirm=r["token"], max_runs=1)["ok"])


class LeftAttemptFolder(_ExperimentBase):
    def test_an_attempt_folder_left_before_its_start_was_recorded_does_not_block(self):
        r = X.plan(self.root, "ema-spread", "en")
        d = Path(r["experiment_dir"])
        (d / "cells" / "S0-7__reference" / "a1").mkdir(parents=True)
        out = X.run(self.root, "ema-spread", confirm=r["token"])
        self.assertTrue(out["ok"], out)
        st = X.status(self.root, "ema-spread")
        self.assertEqual(st["remaining"], [])
        self.assertEqual(st["counters"]["pinets_attempts"], 22)
        c = next(c for c in st["cells"] if c["cell"] == "S0-7:reference")
        self.assertEqual(c["state"], "done")
        self.assertTrue(c["run_dir"].endswith(os.path.join("S0-7__reference", "a2")), c["run_dir"])
        self.assertEqual(list((d / "cells" / "S0-7__reference" / "a1").iterdir()), [])
        self.assertTrue(X.result(self.root, "ema-spread")["ok"])


class LeftReplayAttemptFolder(unittest.TestCase):
    setUp = TP.PrefixReplay.setUp
    tearDown = TP.PrefixReplay.tearDown

    def test_a_replay_attempt_folder_left_by_an_interruption_does_not_block(self):
        r = R.plan(self.root, "moved-line", lang="en")
        d = Path(r["replay_dir"])
        (d / "cells" / "full" / "a1").mkdir(parents=True)
        out = R.run(self.root, "moved-line", confirm=r["token"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["new_pinets_attempts"], 2)
        st = R.status(self.root, "moved-line")
        self.assertEqual(st["remaining"], [])
        self.assertEqual(st["counters"]["pinets_attempts"], 2)
        self.assertTrue(R.result(self.root, "moved-line")["ok"])


if __name__ == "__main__":
    unittest.main()
