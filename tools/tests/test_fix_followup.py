# SPDX-License-Identifier: Apache-2.0
"""Follow-up and resumption of the local-test work session (tools/pws_workspace/live.py,
recommend.py): a stale watch.pid never designates a foreign process, an interrupted computation is
recovered, two follow-ups never compute one save twice, a copied or moved session uses the files of
its own workspace (or says why it cannot resume), and a session written by an earlier version names
its comparable earlier results. No engine call: `local_test.run` is replaced by fakes."""
import collections
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import live, local_test, recommend
from tools.tests.test_local_test_inspect import _artifacts


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class _Session(unittest.TestCase):
    """A workspace with one session work target whose files exist."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws followup "))
        self.root = self.tmp / "ws"
        self.wd = self.root / live.WORK / "x"; self.wd.mkdir(parents=True)
        self.src = self.wd / "S.pine"; self.src.write_text("//@version=6\nindicator('x')\nplot(close)\n")
        self.reg = self.root / "scripts" / "x" / "S.pine"; self.reg.parent.mkdir(parents=True); self.reg.write_text(self.src.read_text())
        self.ds = self.root / local_test.RUNTIME / "datasets" / "d.json"; self.ds.parent.mkdir(parents=True); self.ds.write_text("{}")
        self.sess = {"slug": "x", "work_source": str(self.src), "registered_source": str(self.reg), "dataset": str(self.ds),
                     "language": "en", "token": "t1", "started_at": "2026-11-22T22:38:26.000000Z"}
        (self.root / live.SESSION).write_text(json.dumps(self.sess))
        self.victims = []

    def tearDown(self):
        for p in self.victims:
            if p.poll() is None:
                p.kill()
            p.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)


class StalePid(_Session):
    """INT-1: a watch.pid left behind names a process number that now belongs to another program."""
    def _victim(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.victims.append(p); return p

    def test_status_does_not_call_a_foreign_process_the_follow_up(self):
        v = self._victim()
        live._write_json(self.wd / "watch.pid", {"pid": v.pid, "token": "t1", "started_at": "2026-11-22T22:38:27Z"})
        st = live.status(self.root)
        self.assertFalse(st["watch"]["alive"])
        self.assertIn("stale", st["watch"])
        self.assertIn("follow-up not running", st["wait"]["outcome"])

    def test_stop_never_signals_a_foreign_process(self):
        v = self._victim()
        live._write_json(self.wd / "watch.pid", {"pid": v.pid, "token": "t1", "started_at": "2026-11-22T22:38:27Z"})
        r = live.stop_watch(self.root)
        time.sleep(0.3)
        self.assertIsNone(v.poll(), "the foreign process was signalled")
        self.assertFalse((self.wd / "watch.pid").exists())
        self.assertTrue(r.get("not_signalled"))

    def test_follow_up_removes_its_own_pid_file_when_it_ends(self):
        live._write_json(self.wd / "watch.pid", {"pid": os.getpid(), "token": "t1", "started_at": live._now()})
        live._write_json(self.wd / "latest.json", {"state": "ok", "revision_sha256": _sha(self.src), "seq": 1})
        th = threading.Thread(target=live.watch, args=(self.root,), kwargs={"quiet": 0.1, "poll": 0.05, "max_idle": 0.3})
        with mock.patch.object(live, "compute"):
            th.start(); th.join(timeout=10)
        self.assertFalse(th.is_alive())
        self.assertFalse((self.wd / "watch.pid").exists())


class Interrupted(_Session):
    """INT-3: a computation interrupted (Ctrl-C, or the process killed) never leaves `running` forever."""
    def test_ctrl_c_during_the_computation_is_recorded_and_recovered(self):
        def boom(*a, **k):
            raise KeyboardInterrupt
        with mock.patch.object(local_test, "run", side_effect=boom), mock.patch.object(live, "write_work_frame"):
            with self.assertRaises(KeyboardInterrupt):
                live.compute(self.root, self.sess, reason="start")
        lt = json.loads((self.wd / "latest.json").read_text())
        self.assertNotEqual(lt["state"], "running")
        st = live.status(self.root)
        self.assertIsNone(st["computing"])
        self.assertIn("interrupted", st["wait"]["outcome"])
        self._fresh_watcher_computes_once()

    def test_a_killed_computation_is_detected_and_recomputed(self):
        rev = _sha(self.src)                                            # what a killed process leaves behind
        live._write_json(self.wd / "latest.json", {
            "seq": 4, "slug": "x", "state": "running", "revision_sha256": rev, "reason": "save",
            "updated_at": "2026-11-22T23:00:00.000000Z", "run_id": None, "run_dir": None,
            "computing": {"revision_sha256": rev, "seq": 4, "started_at": "2026-11-22T23:00:00.000000Z", "pid": 999999},
            "result": None, "last_good": None})
        st = live.status(self.root)
        self.assertIsNone(st["computing"])
        self.assertIn("interrupted", st["wait"]["outcome"])
        self._fresh_watcher_computes_once()

    def _fresh_watcher_computes_once(self):
        calls = []

        def fake_run(root, slug, ds, g, lang, source=None, origin=None):
            calls.append(_sha(source))
            return {"ok": False, "run_id": None, "run_dir": None, "error": {"message": "fake"}, "execution_status": None,
                    "source_sha256": _sha(source)}
        with mock.patch.object(local_test, "run", side_effect=fake_run), mock.patch.object(live, "write_work_frame"):
            live.watch(self.root, quiet=0.05, poll=0.02, max_idle=0.8)
        self.assertEqual(calls, [_sha(self.src)])


class TwoFollowUps(_Session):
    """INT-5: two follow-ups started on one session never compute the same save twice."""
    def test_one_computation_per_save(self):
        calls = collections.Counter(); lock = threading.Lock()

        def fake_run(root, slug, ds, g, lang, source=None, origin=None):
            rev = _sha(source)
            with lock:
                calls[rev] += 1
            time.sleep(0.2)
            return {"ok": False, "run_id": None, "run_dir": None, "error": {"message": "fake"}, "execution_status": None,
                    "source_sha256": rev}
        live._write_json(self.wd / "latest.json", {"state": "failed", "revision_sha256": _sha(self.src), "seq": 1,
                                                    "result": {"revision_sha256": _sha(self.src), "state": "failed"}})
        real_sha = live._sha

        def slow_sha(path):                                             # widens the check-then-compute window
            time.sleep(0.05); return real_sha(path)
        with mock.patch.object(local_test, "run", side_effect=fake_run), mock.patch.object(live, "write_work_frame"), \
                mock.patch.object(live, "_sha", side_effect=slow_sha):
            ths = [threading.Thread(target=live.watch, args=(self.root,),
                                    kwargs={"quiet": 0.15, "poll": 0.03, "max_idle": 3}) for _ in range(2)]
            for t in ths:
                t.start()
            base = self.src.read_text()
            for i in range(5):
                time.sleep(0.6)
                self.src.write_text(base + "// save %d\n" % i)
            for t in ths:
                t.join(timeout=20)
        self.assertTrue(calls)
        self.assertEqual(max(calls.values()), 1, dict(calls))


class MovedSession(unittest.TestCase):
    """SES-1: a workspace copied elsewhere keeps the absolute paths of its session; the copy must use
    its own files, or say why it cannot resume."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pws moved "))
        self.a = self.tmp / "a"; wd = self.a / live.WORK / "x"; wd.mkdir(parents=True)
        (wd / "S.pine").write_text("//@version=6\nindicator('a')\n")
        ds = self.a / local_test.RUNTIME / "datasets" / "d.json"; ds.parent.mkdir(parents=True); ds.write_text("{}")
        reg = self.a / "scripts" / "x" / "S.pine"; reg.parent.mkdir(parents=True); reg.write_text("//@version=6\nindicator('a')\n")
        (self.a / live.SESSION).write_text(json.dumps({
            "slug": "x", "work_source": str(wd / "S.pine"), "registered_source": str(reg), "dataset": str(ds),
            "language": "en", "token": "t1", "started_at": "2026-11-22T22:38:26.000000Z"}))
        self.b = self.tmp / "b"; shutil.copytree(self.a, self.b)
        (self.b / live.WORK / "x" / "S.pine").write_text("//@version=6\nindicator('b, edited in the copy')\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_copy_follows_its_own_work_file(self):
        st = live.status(self.b)
        self.assertTrue(st["ok"])
        self.assertEqual(st["current_revision_sha256"], _sha(self.b / live.WORK / "x" / "S.pine"))
        for k in ("work_source", "registered_source", "dataset"):
            self.assertTrue(Path(st["session"][k]).resolve().is_relative_to(self.b.resolve()), k)
        self.assertTrue(st["session"]["relocated"]["from"])

    def test_copy_without_its_files_says_why_it_cannot_resume(self):
        (self.b / live.WORK / "x" / "S.pine").unlink()
        st = live.status(self.b)
        self.assertFalse(st["ok"])
        self.assertIn("S.pine", st["reason"])
        with self.assertRaises(ValueError):
            live.expect(self.b, change=["values"])
        self.assertFalse(live.spawn_watch(self.b)["started"])

    def test_doctor_names_the_relocation(self):
        from tools.pws_workspace import doctor
        rows = [r for r in doctor.run_doctor(self.b) if r["check"] == "local-test-session"]
        self.assertEqual([r["severity"] for r in rows], ["WARNING"])
        self.assertIn("another workspace", rows[0]["detail"])


class BarOutsideTheData(unittest.TestCase):
    """ADE-11: a bar outside the dataset is refused, never read as an absent value."""
    def test_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="pws bar ")); self.addCleanup(shutil.rmtree, tmp, True)
        _artifacts(tmp, n=30)
        self.assertEqual(live.inspect(tmp, tmp, bar=29)["values"]["RSI"], 64.5)
        for bar in (30, 500, -1):
            with self.assertRaises(ValueError):
                live.inspect(tmp, tmp, bar=bar)


def _run(dirpath, run_id, src_text, stamp, ds_from=None):
    """One fake PASS run of the work copy, with the fields a comparability check reads."""
    dirpath.mkdir(parents=True)
    _artifacts(dirpath, run_id=run_id)
    if ds_from:
        shutil.copyfile(ds_from / "dataset.json", dirpath / "dataset.json")
    (dirpath / "S.pine").write_text(src_text)
    rep = json.loads((dirpath / "run.json").read_text())
    rep.update(source_sha256=hashlib.sha256(src_text.encode()).hexdigest(), timestamp=stamp,
               dataset_sha256=_sha(dirpath / "dataset.json"),
               dataset_descriptor={"price_scale": 100}, configuration={}, capabilities_used={})
    (dirpath / "run.json").write_text(json.dumps(rep, indent=1))
    (dirpath / "local-test.json").write_text(json.dumps({"origin": "work", "source_snapshot": "S.pine", "run_id": run_id,
                                                         "execution_status": "PINETS_EXECUTION_PASS"}))
    return rep


class EarlierVersionSession(_Session):
    """ADE-04: latest.json written by an earlier version (no `result`, no `qualification`) while the
    session has earlier successful results of other revisions."""
    def setUp(self):
        super().setUp()
        base = self.root / local_test.RUNTIME / "x"
        self.old_text = "//@version=6\nindicator('x')\nplot(ta.rsi(close, 14))\n"
        self.cur_text = self.src.read_text()
        self.r_old = base / "20261122T230456Z-04ef13a9"
        _run(self.r_old, "pexec-old", self.old_text, "2026-11-22T23:04:56Z")
        self.r_cur = base / "20261122T230458Z-404e2946"
        _run(self.r_cur, "pexec-cur", self.cur_text, "2026-11-22T23:04:58Z", ds_from=self.r_old)
        good = {"revision_sha256": _sha(self.src), "run_dir": str(self.r_cur), "run_id": "pexec-cur"}
        live._write_json(self.wd / "latest.json", {           # the 2026-11-22 format
            "engine_invocations": 1, "error": None, "execution_status": "PINETS_EXECUTION_PASS", "last_good": good,
            "reason": "save", "revision_sha256": _sha(self.src), "run_dir": str(self.r_cur), "run_id": "pexec-cur",
            "seq": 9, "slug": "x", "state": "ok", "updated_at": "2026-11-22T23:04:58.973440Z"})

    def test_next_names_the_comparable_earlier_result(self):
        r = recommend.next_check(self.root)
        text = json.dumps(r)
        self.assertNotIn("no earlier successful result in this session", text)
        nc = r["next_check"]
        self.assertEqual(nc["kind"], "compare-with-earlier-result")
        self.assertEqual(nc["reference"]["run_id"], "pexec-old")
        self.assertTrue(nc["comparability"]["comparable"])
        self.assertIn("--compare-run-id pexec-old", nc["command"])
        self.assertTrue(any("earlier version" in m for m in r["missing"]))

    def test_a_not_comparable_earlier_result_is_not_proposed(self):
        rep = json.loads((self.r_old / "run.json").read_text()); rep["pinets_version"] = "0.9.0"
        (self.r_old / "run.json").write_text(json.dumps(rep))
        r = recommend.next_check(self.root)
        self.assertNotEqual(r["next_check"]["kind"], "compare-with-earlier-result")
        self.assertIn("pinets_version", json.dumps(r["next_check"]))

    def test_impact_uses_the_earlier_result_as_reference(self):
        r = live.impact_of_change(self.root)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["reference"]["run_id"], "pexec-old")
        self.assertIn("session-history", r["reference"]["origin"])


if __name__ == "__main__":
    unittest.main()


class ExpectationOfAnotherReference(_Session):
    """ADE-12 in `next`: after A -> X -> Y -> X, the expectation declared on X against A is not applied to the
    comparison of X with Y."""
    def test_not_applied(self):
        x = live._sha(self.src)
        res = {"seq": 4, "revision_sha256": x, "state": "ok", "run_id": "pexec-x2", "run_dir": str(self.tmp / "x2")}
        live._write_json(self.wd / "latest.json", dict(res, result=res, last_good=res, qualification={
            "compared_with": {"run_id": "pexec-y", "revision_sha256": "c" * 64, "run_dir": str(self.tmp / "y")},
            "result": {"run_id": "pexec-x2"}, "change": "values", "facets": {}}))
        live._write_json(self.wd / live.EXPECT, {x: {"revision_sha256": x, "declared_at": "2026-11-22T23:00:00Z",
                                                     "change": ["values"], "unchanged": [], "note": "",
                                                     "reference": {"run_id": "pexec-a", "revision_sha256": "a" * 64}}})
        r = recommend.next_check(self.root)
        self.assertIsNone(r["expectation"])
        self.assertIn("does not apply to this comparison", r["missing"][0])
