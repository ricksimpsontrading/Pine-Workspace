# SPDX-License-Identifier: Apache-2.0
"""G1-G2: `local-test experiment plan | run | status | result` — a declared, paired and resumable experiment
(EMA spread 10/30 against 20/60 on synthetic series). The engine is replaced here by a Python stand-in that writes
well-formed run reports (values rounded as roundValue does); the real PineTS runs are in the lot's evidence."""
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

from tools.pws_workspace import annex_reader, experiment as X, local_test, qualify, regime_series

REPO = Path(__file__).resolve().parents[2]
FP = "a" * 64


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Engine:
    """Stand-in for local_test.execute (PineTS) and for the Node calls (compare, fingerprint)."""

    def __init__(self):
        self.calls, self.node = [], []
        self.fp, self.fail = FP, None
        self.inconclusive = set()

    def execute(self, root, run_dir, src, ds, graphics=False):
        self.calls.append((Path(src).name, Path(ds).name))
        if self.fail:
            r = self.fail(len(self.calls), Path(run_dir), src, ds)
            if r is not None:
                return r
        return self.write(Path(run_dir), Path(src), Path(ds))

    def write(self, run_dir, src, ds, mutate=None):
        shutil.copyfile(ds, run_dir / "dataset.json"); shutil.copyfile(src, run_dir / src.name)
        data = json.loads(ds.read_text())
        text = src.read_text()
        fast, slow = (10, 30) if "ema(close, 10)" in text else (20, 60)
        closes = [b["c"] / 100 for b in data["bars"]]
        vals = X.independent_spread(closes, fast, slow)
        vals = [None if v is None else (0 if v == 0 else float("%.12g" % v)) for v in vals]
        if mutate:
            vals = mutate(vals)
        norm = {"schema": "pws-pinets-norm-v2", "plots": {"Spread": [{"t": b["t"], "v": v} for b, v in zip(data["bars"], vals)]},
                "alerts": [], "warnings": [], "internal_keys_present": []}
        rep = {"schema": "pws-pinets-run-v1", "run_id": "pexec-%s" % uuid.uuid4(),
               "timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "source": str(run_dir / src.name), "source_sha256": sha(src.read_bytes()),
               "dataset": str(run_dir / "dataset.json"), "dataset_sha256": sha(ds.read_bytes()),
               "dataset_descriptor": data["descriptor"], "configuration": {}, "pinets_version": "0.13.1",
               "executor_fingerprint": self.fp, "normalization_schema": "pws-pinets-norm-v2",
               "capabilities_used": {}, "unclassified_tokens": [], "execution_status": "PINETS_EXECUTION_PASS",
               "error": None, "normalized": norm, "normalized_payload_sha256": annex_reader.payload_sha256(norm)}
        (run_dir / "run.json").write_text(json.dumps(rep, indent=2) + "\n")
        return subprocess.CompletedProcess([], 0, "", ""), rep, run_dir / src.name

    def node_call(self, root, args, timeout=120):
        self.node.append(args[0] if args[0] == "fingerprint.mjs" else args[1])
        if args[0] == "fingerprint.mjs":
            return subprocess.CompletedProcess(args, 0, json.dumps({"executor_fingerprint": self.fp}), "")
        a, b = (json.loads(Path(args[args.index(k) + 1]).read_text()) for k in ("--a", "--b"))
        reasons = qualify.report_reasons(a, b)
        if (Path(args[args.index("--a") + 1]).parent.parent.name, Path(args[args.index("--b") + 1]).parent.parent.name) in self.inconclusive:
            reasons = reasons or ["dataset_sha256"]
        st = ("PINETS_INCONCLUSIVE" if reasons else "PINETS_REGRESSION_UNCHANGED"
              if a["normalized_payload_sha256"] == b["normalized_payload_sha256"] else "PINETS_REGRESSION_CHANGED")
        return subprocess.CompletedProcess(args, 0, json.dumps({"status": st, "comparable": not reasons, "reasons": reasons}), "")


class Experiment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        pe = self.root / "tools" / "pine_exec"; (pe / "node_modules" / "pinets").mkdir(parents=True)
        shutil.copyfile(REPO / "tools" / "pine_exec" / "normalize.mjs", pe / "normalize.mjs")
        (pe / "node_modules" / "pinets" / "package.json").write_text('{"version": "0.13.1"}')
        self.eng = Engine()
        self.patches = [mock.patch.object(local_test, "execute", side_effect=self.eng.execute),
                        mock.patch.object(X, "_node_call", side_effect=self.eng.node_call)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def plan(self):
        return X.plan(self.root, "ema-spread", "fr")

    def reports(self, d):
        return {str(p.relative_to(d)): sha(p.read_bytes()) for p in sorted(d.glob("cells/*/*/run.json"))}

    def test_plan_freezes_everything_and_computes_nothing(self):
        r = self.plan()
        d = Path(r["experiment_dir"]); p = json.loads((d / "plan.json").read_text())
        self.assertEqual(self.eng.calls, [])
        self.assertEqual(len(p["cells"]), 22)
        self.assertEqual([c["phase"] for c in p["cells"]].count("development"), 14)
        self.assertEqual([c["phase"] for c in p["cells"]].count("determinism"), 2)
        self.assertEqual([c["phase"] for c in p["cells"]].count("reserved"), 6)
        self.assertEqual(p["cells"][0]["id"], "S0-7:reference"); self.assertEqual(p["cells"][1]["id"], "S0-7:variant")
        for s in p["series"]:
            self.assertEqual(sha((d / s["file"]).read_bytes()), s["sha256"])
        for v in p["versions"].values():
            self.assertEqual(sha((d / v["file"]).read_bytes()), v["sha256"])
        self.assertEqual([(e["series"], e["seed"], e.get("replaced")) for e in p["seed_check"]["reserved"]],
                         [("S1-R", 201, None), ("S2-R", 211, None), ("S3-R", 221, None)])
        self.assertEqual(p["seed_check"]["development_series_seen_before_plan"], ["S0-7", "S1-101", "S1-102"])
        self.assertEqual(p["engine"], {"pinets_version": "0.13.1", "executor_fingerprint": FP, "normalization_schema": "pws-pinets-norm-v2"})
        self.assertIn("22 calculs PineTS prévus", r["presentation"]); self.assertIn("plafond absolu 24", r["presentation"])
        self.assertIn("Rien n'est calculé avant votre confirmation", r["presentation"])
        s0 = next(s for s in p["series"] if s["id"] == "S0-7")
        self.assertEqual(s0["sha256"], "65bb3837349c878e427ddde6da3a6ba89c836878dcb19c8de1db1c8833f16b9b")   # = lcg-7-500
        refused = X.run(self.root, "ema-spread")
        self.assertFalse(refused["ok"]); self.assertIn("not confirmed", refused["error"])
        self.assertFalse(X.run(self.root, "ema-spread", confirm="wrong")["ok"])
        self.assertEqual(self.eng.calls, [])

    def test_a_reserved_seed_used_before_or_sharing_a_state_is_replaced(self):
        defn = X.definition("ema-spread")
        defn["series"][7]["spec"]["seed"] = 101                                    # seen in the parameter choice
        defn["series"][8]["spec"]["seed"] = regime_series.stream_states(111, 50)[20]  # a state of S2-111's stream
        check, seeds = X.seed_check(defn)
        r = {e["series"]: e for e in check["reserved"]}
        self.assertEqual(r["S1-R"]["replaced"]["from"], 101); self.assertEqual(seeds["S1-R"], 1101)
        self.assertIn("replaced", r["S2-R"]); self.assertNotEqual(seeds["S2-R"], defn["series"][8]["spec"]["seed"])
        self.assertNotIn("replaced", r["S3-R"])

    def test_stop_after_five_then_resume_gives_22_and_keeps_the_reports(self):
        r = self.plan(); d = Path(r["experiment_dir"])
        a = X.run(self.root, "ema-spread", confirm=r["token"], max_runs=5)
        self.assertEqual((a["stopped"], a["new_pinets_attempts"]), ("max-runs", 5))
        st = a["status"]
        self.assertEqual(st["by_phase"]["development"]["done"], ["S0-7:reference", "S0-7:variant", "S1-101:reference",
                                                                "S1-101:variant", "S1-102:reference"])
        self.assertIn("S1-102:variant", st["remaining"])                         # stopped inside a pair
        kept = self.reports(d)
        self.assertEqual(len(kept), 5)
        b = X.run(self.root, "ema-spread")
        self.assertIsNone(b["stopped"])
        self.assertEqual(len(self.eng.calls), 22)
        self.assertEqual({k: v for k, v in self.reports(d).items() if k in kept}, kept)
        c = b["status"]["counters"]
        self.assertEqual((c["pinets_attempts"], c["node_compare"], c["node_identity"]), (22, 12, 3))
        self.assertEqual(c["pinets_attempts_by_phase"], {"development": 14, "determinism": 2, "reserved": 6})
        ev = X._events(d)
        dev = next(i for i, e in enumerate(ev) if e["event"] == "development_result_recorded")
        first_res = next(i for i, e in enumerate(ev) if e["event"] == "attempt_started" and e["phase"] == "reserved")
        self.assertLess(dev, first_res)
        res = X.result(self.root, "ema-spread")
        self.assertTrue(res["order"]["development_recorded_before_any_reserved_attempt"])
        for ph in ("development", "reserved"):
            self.assertTrue(res[ph]["matches_the_reports_now"], ph)
            for row in res[ph]["result"]["series"]:
                self.assertTrue(row["independent_check"]["verified"], row["series"])
        self.assertTrue(all(x["deterministic"] for x in res["development"]["result"]["determinism"]))
        self.assertEqual(set(res["found_again"]), {"S1/flips", "S2/lag", "S2/counter_trend_flips", "S3/lag", "S3/counter_trend_flips"})
        self.assertEqual(self.eng.calls[0], ("reference.pine", "S0-7.json"))

    def test_an_interrupted_attempt_counts_and_is_redone_or_recovered(self):
        r = self.plan(); d = Path(r["experiment_dir"])
        self.eng.fail = lambda n, *a: (_ for _ in ()).throw(KeyboardInterrupt()) if n == 3 else None
        with self.assertRaises(KeyboardInterrupt):
            X.run(self.root, "ema-spread", confirm=r["token"])
        st = X.status(self.root, "ema-spread")
        self.assertEqual(st["counters"]["pinets_attempts"], 3)
        self.assertEqual([c["cell"] for c in st["cells"] if c["state"] == "interrupted"], ["S1-101:reference"])
        eng = self.eng
        def killed_after_report(n, rd, src, ds):                                  # report written, finish never recorded
            if n == 5:
                eng.write(rd, Path(src), Path(ds)); raise KeyboardInterrupt()
        self.eng.fail = killed_after_report
        with self.assertRaises(KeyboardInterrupt):
            X.run(self.root, "ema-spread")
        self.eng.fail = None
        X.run(self.root, "ema-spread")
        ev = X._events(d)
        self.assertEqual([e["cell"] for e in ev if e["event"] == "attempt_recovered"], ["S1-101:variant"])
        self.assertEqual([e["cell"] for e in ev if e["event"] == "attempt_abandoned"], ["S1-101:reference"])
        st = X.status(self.root, "ema-spread")
        self.assertEqual(st["counters"]["pinets_attempts"], 23)                  # 22 + the interrupted one
        self.assertEqual(st["remaining"], [])

    def test_the_ceiling_holds_and_failures_stay_visible(self):
        r = self.plan()
        self.eng.fail = lambda n, rd, *a: (subprocess.CompletedProcess([], 5, "", "infrastructure"), {}, None)
        a = X.run(self.root, "ema-spread", confirm=r["token"])
        self.assertEqual((a["stopped"], a["new_pinets_attempts"]), ("invalid-attempts", 16))   # one try per cell and run
        a = X.run(self.root, "ema-spread")
        self.assertEqual((a["stopped"], a["new_pinets_attempts"]), ("ceiling", 8))
        st = a["status"]
        self.assertEqual(st["counters"]["pinets_attempts"], 24); self.assertEqual(st["budget"]["attempts_left"], 0)
        self.assertEqual(st["counters"]["pinets_attempts_by_phase"]["reserved"], 0)
        res = X.result(self.root, "ema-spread")
        rows = res["development"]["result"]["series"]
        self.assertTrue(all(row["left_out"] == "incomplete" for row in rows))
        self.assertFalse(X.run(self.root, "ema-spread")["new_pinets_attempts"])

    def test_an_engine_that_differs_from_the_plan_computes_nothing(self):
        r = self.plan(); self.eng.fp = "b" * 64
        a = X.run(self.root, "ema-spread", confirm=r["token"])
        self.assertFalse(a["ok"]); self.assertIn("engine differs from the plan", a["error"])
        self.assertEqual(self.eng.calls, [])

    def test_an_altered_report_on_a_copy_is_excluded_and_the_original_untouched(self):
        r = self.plan(); d = Path(r["experiment_dir"])
        X.run(self.root, "ema-spread", confirm=r["token"])
        before = self.reports(d)
        cp = d.parent / (d.name[:-8] + "0" * 8); shutil.copytree(d, cp)
        rj = cp / "cells" / "S1-101__variant" / "a1" / "run.json"
        rep = json.loads(rj.read_text())
        rep["normalized"]["plots"]["Spread"][300]["v"] = -rep["normalized"]["plots"]["Spread"][300]["v"]
        rep["normalized_payload_sha256"] = annex_reader.payload_sha256(rep["normalized"])   # well formed, different bytes
        rj.write_text(json.dumps(rep, indent=2) + "\n")
        res = X.result(self.root, "ema-spread", cp.name)
        self.assertFalse(res["development"]["matches_the_reports_now"])
        row = next(x for x in res["development"]["now"]["series"] if x["series"] == "S1-101")
        self.assertEqual(row["left_out"], "altered")
        self.assertIn("S1-101", [x["series"] for x in res["development"]["now"]["scenarios"]["S1"]["series_left_out"]])
        st = X.status(self.root, "ema-spread", cp.name)
        self.assertEqual([c["cell"] for c in st["cells"] if c["state"] == "altered"], ["S1-101:variant"])
        self.assertTrue(X.result(self.root, "ema-spread", d.name)["development"]["matches_the_reports_now"])
        self.assertEqual(self.reports(d), before)

    def test_an_incomparable_pair_is_left_out_with_its_reasons(self):
        r = self.plan()
        self.eng.inconclusive = {("S2-111__reference", "S2-111__variant")}
        X.run(self.root, "ema-spread", confirm=r["token"])
        res = X.result(self.root, "ema-spread")
        row = next(x for x in res["development"]["result"]["series"] if x["series"] == "S2-111")
        self.assertEqual(row["left_out"], "incomparable"); self.assertIn("runner: dataset_sha256", row["why"])
        self.assertIn("S2-111", [x["series"] for x in res["development"]["result"]["scenarios"]["S2"]["series_left_out"]])

    def test_status_and_result_start_no_program(self):
        r = self.plan(); X.run(self.root, "ema-spread", confirm=r["token"], max_runs=3)
        n = len(self.eng.calls)
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no program")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no program")):
            self.assertTrue(X.status(self.root, "ema-spread")["ok"])
            self.assertTrue(X.result(self.root, "ema-spread")["ok"])
        self.assertEqual(len(self.eng.calls), n)


class Measures(unittest.TestCase):
    P = {"measures": {"warm_up_bars": 2, "trend_onset_bar": 4, "confirm_bars": 3, "min_regime_share": 0.6},
         "regime_rule": {"window": 2, "range_max": 0.2, "trend_min": 0.35}}

    def test_zero_keeps_the_sign_and_an_absent_value_breaks_the_chain(self):
        c = X.carried(X.signs([1, 0, -1, None, -1, 0, 1]))
        self.assertEqual(c, [1, 1, -1, None, -1, -1, 1])
        self.assertEqual([i for i in range(len(c)) if X.flip_at(c, i)], [2, 6])     # once each, none across None
        self.assertEqual(X.carried(X.signs([0, 0, 1])), [0, 0, 1])
        self.assertFalse(X.flip_at(X.carried(X.signs([0, 1])), 1))                   # from no orientation: not a flip

    def test_regime_thresholds_are_exact(self):
        # window 2: net / path; 1/5 = 0.20 -> range, 7/20 = 0.35 -> trend
        self.assertEqual(X.regime_labels([0, 3, 1], {"window": 2, "range_max": 0.2, "trend_min": 0.35})[2], "range")
        self.assertEqual(X.regime_labels([0, 27, 14], {"window": 2, "range_max": 0.2, "trend_min": 0.35})[2], "trend")

    def lag(self, vals):
        s = {"regimes_by_construction": [{"from": 0, "to": 3, "kind": "range"}, {"from": 4, "to": len(vals) - 1, "kind": "trend", "direction": "up"}]}
        return X.measure_lag(s, list(range(0, 10 * len(vals), 10)), {"reference": vals}, self.P)["reference"]

    def test_lag_start_confirmation_already_oriented_and_never_confirmed(self):
        r = self.lag([-1, -1, -1, -1, -1, 1, 1, 1, 1, 1])
        self.assertEqual((r["status"], r["start_bar"], r["confirmation_bar"], r["start_lag"], r["confirmation_lag"]), ("confirmed", 5, 7, 1, 3))
        r = self.lag([-1, 1, 1, 1, 1, 1, 1, -1, 1, 1])
        self.assertEqual((r["status"], r["oriented_since_bar"], r["start_lag"]), ("already_oriented", 1, None))
        r = self.lag([1, 1, 1, 1, -1, 1, 1, -1, 1, 1])
        self.assertEqual((r["status"], r["confirmation_lag"]), ("never_confirmed", None))
        r = self.lag([1, 1, 1, 1, 1, -1, 1, 1, 1, 1])                               # oriented, broken after the onset
        self.assertEqual((r["status"], r["start_lag"], r["counter_trend_flips"]), ("confirmed", 2, 0))
        r = self.lag([-1, -1, -1, -1, -1, 1, 1, 1, -1, 1, 1, 1])                   # the turn into the trend is not counted
        self.assertEqual((r["confirmation_bar"], r["counter_trend_flips"], r["counter_trend_flip_bars"]), (7, 2, [8, 9]))
        self.assertIsNone(self.lag([1, 1, 1, 1, -1, 1, 1, -1, 1, 1])["counter_trend_flips"])


class Series(unittest.TestCase):
    def test_the_python_writer_reproduces_the_adapter_dataset_bytes(self):
        _, _, text, digest = regime_series.build({"generator": "lcg-ohlcv-v1", "seed": 42, "bars": 60, "base_cents": 10000, "vol_cents": 150})
        f = REPO / "tools" / "pine_exec" / "calibration" / "datasets" / "lcg-42-60.json"
        self.assertEqual(text.encode(), f.read_bytes())

    def test_regime_text_is_the_adapters_canonical_text(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        desc, bars, text, _ = regime_series.build({"generator": "pws-regime-ohlcv-v1", "seed": 111, "base_cents": 10000, "vol_cents": 150,
                                                    "segments": [{"kind": "range", "bars": 20, "revert_pct": 10}, {"kind": "trend", "bars": 10, "drift_cents": 45}]})
        script = ("import { canonicalDatasetText } from './datasets.mjs';let s='';process.stdin.on('data',c=>s+=c);"
                  "process.stdin.on('end',()=>{const j=JSON.parse(s);process.stdout.write(canonicalDatasetText(j.descriptor,j.bars));});")
        p = subprocess.run([node, "--input-type=module", "-e", script], cwd=REPO / "tools" / "pine_exec",
                           input=json.dumps({"descriptor": desc, "bars": bars}), capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr); self.assertEqual(p.stdout, text)

    def test_regime_construction(self):
        desc, bars, _, _ = regime_series.build({"generator": "pws-regime-ohlcv-v1", "seed": 111, "base_cents": 10000, "vol_cents": 150,
                                                "segments": [{"kind": "range", "bars": 240, "revert_pct": 10}, {"kind": "trend", "bars": 160, "drift_cents": 45}]})
        self.assertEqual(desc["regimes_by_construction"], [{"from": 0, "to": 239, "kind": "range"}, {"from": 240, "to": 399, "kind": "trend", "direction": "up"}])
        self.assertGreater(bars[-1]["c"] - bars[239]["c"], 160 * 45 // 2)


if __name__ == "__main__":
    unittest.main()
