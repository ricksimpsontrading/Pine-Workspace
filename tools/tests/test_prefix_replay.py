# SPDX-License-Identifier: Apache-2.0
"""G3: `local-test replay plan | run | status | result` and `local-test objects` — the position of a line at the
close of a chosen bar, read in the final state of a calculation stopped at that bar (exact prefix of the dataset,
written outside the adapter). The engine is replaced here by a Python stand-in that simulates the demo line and
writes well-formed reports and annexes; no PineTS calculation."""
import datetime
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tools.pws_workspace import annex_reader, experiment as X, local_test, prefix_replay as R, qualify

REPO = Path(__file__).resolve().parents[2]
FP = "c" * 64
LASTBAR = ('//@version=6\nindicator("Last bar line", overlay = true)\nvar line l = na\nif bar_index == 90\n'
           '    l := line.new(bar_index, close, bar_index + 30, close)\nif barstate.islast\n'
           '    line.set_xy1(l, bar_index, close)\nplot(close, "Close")\n')


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Engine:
    def __init__(self):
        self.calls, self.node, self.fail, self.drop = [], [], None, None

    def execute(self, root, run_dir, src, ds, graphics=False):
        self.calls.append((Path(src).name, Path(ds).name))
        if self.fail:
            return self.fail()
        run_dir, src, ds = Path(run_dir), Path(src), Path(ds)
        shutil.copyfile(ds, run_dir / "dataset.json"); shutil.copyfile(src, run_dir / src.name)
        data = json.loads(ds.read_text()); bars = data["bars"]; n = len(bars); text = src.read_text()
        c = [b["c"] / 100 for b in bars]
        lines = []
        if n > 90:
            ln = {"id": 1, "x1": 90, "y1": c[90], "x2": 120, "y2": c[90], "xloc": "bi", "_deleted": False, "channel": "__lines__"}
            if "bar_index == 150" in text and n > 150:
                ln.update(x1=150, y1=c[150], x2=180, y2=c[150])
            if "barstate.islast" in text:
                ln.update(x1=n - 1, y1=c[n - 1])
            if self.drop:
                ln.pop(self.drop)
            lines.append(ln)
        annex = {"schema": "pws-pinets-graphics-v0.2-exp", "drawings": {"lines": lines}, "drawings_scope": "final-state", "series": []}
        (run_dir / "graphics.json").write_text(json.dumps(annex))
        norm = {"schema": "pws-pinets-norm-v2", "plots": {"Close": [{"t": b["t"], "v": v} for b, v in zip(bars, c)]},
                "alerts": [], "warnings": [], "internal_keys_present": []}
        rep = {"schema": "pws-pinets-run-v1", "run_id": "pexec-%s" % uuid.uuid4(),
               "timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "source_sha256": sha(src.read_bytes()), "dataset_sha256": sha(ds.read_bytes()), "dataset_descriptor": data["descriptor"],
               "configuration": {}, "capabilities_used": {}, "pinets_version": "0.13.1", "executor_fingerprint": FP,
               "normalization_schema": "pws-pinets-norm-v2", "execution_status": "PINETS_EXECUTION_PASS", "error": None,
               "normalized": norm, "normalized_payload_sha256": annex_reader.payload_sha256(norm),
               "graphics_annex": {"sha256": sha((run_dir / "graphics.json").read_bytes())}}
        (run_dir / "run.json").write_text(json.dumps(rep, indent=1))
        return subprocess.CompletedProcess([], 0, "", ""), rep, run_dir / src.name

    def node_call(self, root, args, timeout=120):
        self.node.append(args[0])
        return subprocess.CompletedProcess(args, 0, json.dumps({"executor_fingerprint": FP}), "")


def fake_check(root, run_dir):
    run_dir = Path(run_dir)
    rep = X._read_json(run_dir / "run.json") or {}
    ok = (run_dir / "graphics.json").is_file() and (rep.get("graphics_annex") or {}).get("sha256") == sha((run_dir / "graphics.json").read_bytes())
    return {"ok": ok, "code": None if ok else "ALTERED", "detail": None, "annex_schema": None, "annex_version": None}


class PrefixReplay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        pe = self.root / "tools" / "pine_exec"; (pe / "node_modules" / "pinets").mkdir(parents=True)
        shutil.copyfile(REPO / "tools" / "pine_exec" / "normalize.mjs", pe / "normalize.mjs")
        (pe / "node_modules" / "pinets" / "package.json").write_text('{"version": "0.13.1"}')
        self.eng = Engine()
        self.ps = [mock.patch.object(local_test, "execute", side_effect=self.eng.execute),
                   mock.patch.object(X, "_node_call", side_effect=self.eng.node_call),
                   mock.patch.object(local_test, "check", side_effect=fake_check)]
        for p in self.ps:
            p.start()

    def tearDown(self):
        for p in self.ps:
            p.stop()
        self.tmp.cleanup()

    def done(self, name="moved-line"):
        r = R.plan(self.root, name, lang="fr")
        R.run(self.root, name, confirm=r["token"])
        return r

    def test_plan_freezes_the_prefix_and_computes_nothing(self):
        r = R.plan(self.root, "moved-line", lang="fr")
        d = Path(r["replay_dir"]); p = json.loads((d / "plan.json").read_text())
        self.assertEqual(self.eng.calls, [])
        self.assertEqual(p["parent"]["sha256"], "65bb3837349c878e427ddde6da3a6ba89c836878dcb19c8de1db1c8833f16b9b")
        par, pre = json.loads((d / p["parent"]["file"]).read_text()), json.loads((d / p["prefix"]["file"]).read_text())
        self.assertEqual(len(pre["bars"]), 101); self.assertEqual(pre["bars"], par["bars"][:101])
        self.assertEqual(pre["descriptor"]["prefix_of"], {"sha256": p["parent"]["sha256"], "first_bar": 0, "last_bar": 100, "bars": 101, "parent_bars": 500})
        self.assertNotEqual(p["prefix"]["sha256"], p["parent"]["sha256"])
        self.assertIn("2 calculs PineTS prévus, plafond 3 tentatives", r["presentation"])
        self.assertIn("ne conserve que l'état final des objets", r["presentation"])
        self.assertFalse(R.run(self.root, "moved-line")["ok"])
        self.assertEqual(self.eng.calls, [])

    def test_the_position_at_bar_100_comes_from_the_prefix_and_differs_from_the_full_run(self):
        self.done()
        self.assertEqual(self.eng.calls, [("moved-line.pine", "parent.json"), ("moved-line.pine", "prefix-0-100.json")])
        res = R.result(self.root, "moved-line", lang="fr")
        at, full = res["at_bar"]["lines"][0], res["full_run"]["lines"][0]
        self.assertEqual((at["start"], at["end"]), ({"bar": 90, "price": 110.02}, {"bar": 120, "price": 110.02}))
        self.assertEqual((full["start"], full["end"]), ({"bar": 150, "price": 110.8}, {"bar": 180, "price": 110.8}))
        self.assertEqual(res["position_at_bar"]["status"], "established_by_prefix")
        self.assertEqual(res["position_at_bar"]["from_run"], res["prefix_check"]["run_ids"]["prefix"])
        self.assertEqual(res["at_bar"]["run_id"], res["prefix_check"]["run_ids"]["prefix"])
        self.assertEqual(res["full_run"]["run_id"], res["prefix_check"]["run_ids"]["full"])
        self.assertTrue(res["prefix_check"]["passed"]); self.assertEqual(res["prefix_check"]["witness"]["bars_compared"], 101)
        self.assertIn("état final du calcul arrêté à la bougie 100", res["at_bar"]["label"])
        self.assertIn("ce n'est pas la position à la bougie 100", res["full_run"]["label"])
        self.assertIn("ne prouve pas que les objets du run complet", res["witness_note"])
        self.assertEqual(res["counters"]["pinets_attempts"], 2)

    def test_rereading_starts_no_program(self):
        self.done(); n, k = len(self.eng.calls), len(self.eng.node)
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no program")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no program")):
            again = R.run(self.root, "moved-line")
            self.assertEqual(again["new_pinets_attempts"], 0)
            self.assertTrue(R.status(self.root, "moved-line")["ok"]); self.assertTrue(R.result(self.root, "moved-line")["ok"])
        self.assertEqual((len(self.eng.calls), len(self.eng.node)), (n, k))

    def test_the_ceiling_of_three_attempts_holds(self):
        r = R.plan(self.root, "moved-line")
        self.eng.fail = lambda: (subprocess.CompletedProcess([], 5, "", "infrastructure"), {}, None)
        a = R.run(self.root, "moved-line", confirm=r["token"]); b = R.run(self.root, "moved-line")
        self.assertEqual((a["new_pinets_attempts"], b["new_pinets_attempts"], b["stopped"]), (2, 1, "ceiling"))
        self.assertEqual(R.run(self.root, "moved-line")["new_pinets_attempts"], 0)
        res = R.result(self.root, "moved-line")
        self.assertEqual(res["position_at_bar"]["status"], "not_established")
        self.assertEqual(res["counters"]["pinets_attempts"], 3)

    def test_a_last_bar_sensitive_script_is_not_established_despite_an_equal_witness(self):
        lab = self.root / "lab"; shutil.copytree(R.LAB / "moved-line", lab / "last-bar")
        (lab / "last-bar" / "moved-line.pine").write_text(LASTBAR)
        d = json.loads((lab / "last-bar" / "replay.json").read_text()); d["name"] = "last-bar"
        (lab / "last-bar" / "replay.json").write_text(json.dumps(d))
        with mock.patch.object(R, "LAB", lab):
            r = R.plan(self.root, "last-bar", lang="fr")
            self.assertIn("Sensible à la dernière bougie : barstate.islast (ligne 6)", r["presentation"])
            R.run(self.root, "last-bar", confirm=r["token"])
            res = R.result(self.root, "last-bar", lang="fr")
        self.assertTrue(res["prefix_check"]["witness"]["equal"])
        self.assertEqual(res["position_at_bar"]["status"], "not_established")
        self.assertIn("barstate.islast", res["position_at_bar"]["why"][0])
        self.assertIsNone(res["position_at_bar"]["from_run"])

    def test_missing_fields_are_unverifiable_field_by_field(self):
        self.eng.drop = "x2"
        self.done()
        res = R.result(self.root, "moved-line")
        self.assertEqual(res["at_bar"]["lines"][0]["unverifiable"], ["x2: absent or not a finite number"])
        self.assertEqual(res["position_at_bar"]["status"], "not_established")
        self.assertIn("line 1: x2: absent or not a finite number", res["position_at_bar"]["why"])

    def test_an_altered_annex_leaves_the_position_not_established(self):
        r = self.done(); d = Path(r["replay_dir"])
        g = d / "cells" / "prefix" / "a1" / "graphics.json"; a = json.loads(g.read_text())
        a["drawings"]["lines"][0]["x1"] = 95; g.write_text(json.dumps(a))
        res = R.result(self.root, "moved-line")
        self.assertEqual(res["cells"]["prefix"]["state"], "altered")
        self.assertEqual(res["position_at_bar"]["status"], "not_established")
        self.assertNotIn("at_bar", res)

    def test_the_ordinary_comparability_rule_is_unchanged(self):
        r = self.done(); d = Path(r["replay_dir"])
        a, b = (json.loads((d / "cells" / c / "a1" / "run.json").read_text()) for c in ("full", "prefix"))
        self.assertEqual(qualify.report_reasons(a, b), ["dataset_sha256"])

    def test_objects_of_an_ordinary_run_and_time_anchors(self):
        r = self.done(); d = Path(r["replay_dir"]) / "cells" / "full" / "a1"
        o = R.objects(self.root, d, lang="fr")
        self.assertEqual(o["scope"], "final-state"); self.assertIn("ne conserve que l'état final", o["note"])
        g = json.loads((d / "graphics.json").read_text()); ds = json.loads((d / "dataset.json").read_text())
        g["drawings"]["lines"][0].update(xloc="bt", x1=ds["bars"][150]["t"], x2=123)
        (d / "graphics.json").write_text(json.dumps(g))
        rep = json.loads((d / "run.json").read_text()); rep["graphics_annex"]["sha256"] = sha((d / "graphics.json").read_bytes())
        (d / "run.json").write_text(json.dumps(rep))
        ln = R.objects(self.root, d)["lines"][0]
        self.assertEqual(ln["start"]["bar"], 150)
        self.assertIn("x2: time 123 is not the open time of a bar of this run's dataset", ln["unverifiable"])

    def test_the_scan_ignores_comments_and_strings(self):
        src = '//@version=6\n// barstate.islast here\nx = "last_bar_index"\ny = last_bar_index - 1\n'
        self.assertEqual(R.last_bar_scan(src), [{"line": 4, "builtin": "last_bar_index"}])


if __name__ == "__main__":
    unittest.main()
