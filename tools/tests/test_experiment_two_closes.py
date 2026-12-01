# SPDX-License-Identifier: Apache-2.0
"""I1: the `two-closes` experiment — the G1 reference (sign of the EMA 10/30 Spread) against a variant that changes
state only after two consecutive closes on the same side of zero; reused G1 reference runs, declared hypotheses,
verdict grid, archive. The engine is the Python stand-in of test_experiment (no PineTS, no Node)."""
import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tools.pws_workspace import annex_reader, experiment as X, local_test
from tools.tests.test_experiment import Engine, FP, REPO, sha


class TwoClosesEngine(Engine):
    """Writes the Spread for the reference sources and the two-closes State for the variant source."""

    def __init__(self):
        super().__init__()
        self.exec_fail = None

    def write(self, run_dir, src, ds, mutate=None):
        cp, rep, s = super().write(run_dir, src, ds, mutate)
        if "State" in src.read_text():
            spread = [pt["v"] for pt in rep["normalized"]["plots"]["Spread"]]
            state = X.two_closes_state(spread)
            norm = dict(rep["normalized"], plots={"State": [{"t": pt["t"], "v": float(v)} for pt, v in zip(rep["normalized"]["plots"]["Spread"], state)]})
            rep.update(normalized=norm, normalized_payload_sha256=annex_reader.payload_sha256(norm))
        if self.exec_fail and self.exec_fail(src):
            rep.update(execution_status="PINETS_EXECUTION_FAIL", error="stand-in failure")
        (run_dir / "run.json").write_text(json.dumps(rep, indent=2) + "\n")
        return cp, rep, s


class TwoCloses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        pe = self.root / "tools" / "pine_exec"; (pe / "node_modules" / "pinets").mkdir(parents=True)
        shutil.copyfile(REPO / "tools" / "pine_exec" / "normalize.mjs", pe / "normalize.mjs")
        (pe / "node_modules" / "pinets" / "package.json").write_text('{"version": "0.13.1"}')
        self.eng = TwoClosesEngine()
        self.patches = [mock.patch.object(local_test, "execute", side_effect=self.eng.execute),
                        mock.patch.object(X, "_node_call", side_effect=self.eng.node_call)]
        for p in self.patches:
            p.start()
        # a recorded G1 experiment (stand-in engine) and its versioned anchor list
        g = X.plan(self.root, "ema-spread", "en")
        X.run(self.root, "ema-spread", confirm=g["token"])
        self.g1 = Path(g["experiment_dir"])
        lines = ["%s  ./%s" % (sha(f.read_bytes()), f.relative_to(self.g1.parent)) for f in sorted(self.g1.rglob("*")) if f.is_file()]
        self.anchor = self.root / "docs" / "anchor.sha"; self.anchor.parent.mkdir(parents=True)
        self.anchor.write_text("\n".join(lines) + "\n")
        real = X.definition("two-closes")
        real["reuse"] = dict(real["reuse"], experiment="ema-spread/%s" % self.g1.name, anchor="docs/anchor.sha")
        self.defn = real
        self.patches.append(mock.patch.object(X, "definition", side_effect=lambda n: json.loads(json.dumps(real)) if n == "two-closes" else self._orig(n)))
        self._orig = X.definition.__wrapped__ if hasattr(X.definition, "__wrapped__") else X.definition
        self.patches[-1].start()
        self.calls0 = len(self.eng.calls)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_plan_reuses_the_seven_checked_references_and_computes_nothing(self):
        r = X.plan(self.root, "two-closes", "fr")
        self.assertTrue(r["ok"], r)
        d = Path(r["experiment_dir"]); p = json.loads((d / "plan.json").read_text())
        self.assertEqual(len(self.eng.calls), self.calls0)
        reused = [c for c in p["cells"] if c.get("reused")]
        self.assertEqual([c["id"] for c in reused], ["S0-7:reference", "S1-101:reference", "S1-102:reference", "S2-111:reference",
                                                     "S2-112:reference", "S3-121:reference", "S3-122:reference"])
        for c in reused:
            self.assertTrue(c["reused"]["run_id"].startswith("pexec-")); self.assertEqual(c["reused"]["experiment"], "ema-spread/%s" % self.g1.name)
        self.assertEqual(len([c for c in p["cells"] if not c.get("reused")]), 14)
        self.assertEqual(p["versions"]["reference"]["sha256"], "8aeaaee7ecdb455d1cd95fac0e168283cfe489c3985ac5526a42f134518312e2")
        self.assertEqual([(e["series"], e["seed"], e.get("replaced")) for e in p["seed_check"]["reserved"]],
                         [("S1-R301", 301, None), ("S2-R311", 311, None), ("S3-R321", 321, None)])
        self.assertIn("14 calculs PineTS prévus", r["presentation"]); self.assertIn("plafond 16", r["presentation"])
        self.assertIn("S0-7 est un témoin", r["presentation"]); self.assertIn("Rien n'est calculé avant votre confirmation", r["presentation"])
        st = X.status(self.root, "two-closes")
        self.assertEqual(st["budget"]["planned"], 14)
        self.assertEqual(sorted(st["by_phase"]["development"]["done"]), sorted(c["id"] for c in reused))

    def test_an_unusable_reference_refuses_the_plan_with_the_revised_budget(self):
        f = self.g1 / "cells" / "S1-102__reference" / "a1" / "run.json"
        f.write_text(f.read_text().replace('"PINETS_EXECUTION_PASS"', '"PINETS_EXECUTION_PASS" ', 1))
        r = X.plan(self.root, "two-closes", "fr")
        self.assertFalse(r["ok"]); self.assertEqual(r["refused"], "reuse")
        self.assertEqual([x["cell"] for x in r["references_not_usable"]], ["S1-102:reference"])
        self.assertIn("run.json differs from the anchor list (SHA-256)", r["references_not_usable"][0]["reasons"])
        self.assertEqual(r["revised_budget_if_recomputed"], {"planned": 15, "ceiling": 17})
        self.assertFalse((self.root / X.RUNTIME / "two-closes").exists())
        self.assertEqual(len(self.eng.calls), self.calls0)

    def test_campaign_order_budget_verdicts_and_archive(self):
        r = X.plan(self.root, "two-closes", "fr")
        out = X.run(self.root, "two-closes", confirm=r["token"], lang="fr")
        self.assertIsNone(out["stopped"])
        calls = self.eng.calls[self.calls0:]
        self.assertEqual(len(calls), 14)
        self.assertEqual(calls[:8], [("variant.pine", "%s.json" % s) for s in ("S0-7", "S1-101", "S1-102", "S2-111", "S2-112", "S3-121", "S3-122", "S1-101")])
        self.assertEqual(calls[8:], [(v, "%s.json" % s) for s in ("S1-R301", "S2-R311", "S3-R321") for v in ("reference.pine", "variant.pine")])
        d = Path(r["experiment_dir"]); ev = X._events(d)
        dev = next(i for i, e in enumerate(ev) if e["event"] == "development_result_recorded")
        self.assertLess(dev, next(i for i, e in enumerate(ev) if e["event"] == "attempt_started" and e["phase"] == "reserved"))
        res = X.result(self.root, "two-closes", lang="fr")
        for ph in ("development", "reserved"):
            self.assertTrue(res[ph]["matches_the_reports_now"])
            for row in res[ph]["result"]["series"]:
                self.assertTrue(row["independent_check"]["verified"], row["series"])
                self.assertEqual(row["two_closes"]["rule_check"]["acceptances_violating_two_closes"], [])
                self.assertTrue(row["two_closes"]["rule_check"]["state_from_reference_sides_equal"])
        h = res["hypotheses"]
        self.assertIn(h["range"]["status"], ("supported", "refuted_on_reserved", "not_established"))
        tc = res["development"]["result"]["two_closes"]
        self.assertEqual([x["series"] for x in tc["range"]["participating"]], ["S1-101", "S1-102"])
        self.assertEqual([x["series"] for x in tc["range"]["control"]], ["S0-7"])
        for x in tc["range"]["participating"]:          # each variant flip is a reference change one bar earlier: never more flips
            self.assertLessEqual(x["variant"]["flips"], x["reference"]["flips"])
        self.assertTrue(any(line.startswith("Hypothèse latérale") for line in res["summary"]))
        self.assertTrue(any("Bascules acceptées de la variante après le début" in line for line in res["summary"]))
        self.assertTrue(res["development"]["result"]["determinism"][0]["deterministic"])
        c = out["status"]["counters"]
        self.assertEqual((c["pinets_attempts"], c["reused_cells_without_calculation"]), (14, 7))
        # archive: written once, citable, readable without any program and without the runtime or G1 folders
        self.assertTrue(res["archive"]["dir"].startswith("docs/research/experiments/two-closes/"))
        n_calls, n_node = len(self.eng.calls), len(self.eng.node)
        shutil.rmtree(self.root / X.RUNTIME)
        a = X.archived(self.root, "two-closes", d.name, "fr")
        self.assertTrue(a["ok"], a); self.assertTrue(a["measures_follow_from_archived_values"]); self.assertEqual(a["series_rechecked"], 10)
        self.assertEqual((len(self.eng.calls), len(self.eng.node)), (n_calls, n_node))
        self.assertEqual(a["hypotheses_status"]["range"]["status"], h["range"]["status"])
        self.assertEqual(len(a["reuse"]["cells"]), 7)
        vf = next((self.root / a["archive_dir"] / "values").glob("S1-101__variant.json"))
        j = json.loads(vf.read_text()); j["values"][300] = -j["values"][300] or 1.0; vf.write_text(json.dumps(j))
        bad = X.archived(self.root, "two-closes", d.name, "fr")
        self.assertFalse(bad["ok"]); self.assertIn("values/S1-101__variant.json differs from the manifest", bad["manifest"]["problems"])

    def test_an_execution_failure_stops_the_campaign(self):
        r = X.plan(self.root, "two-closes", "fr")
        self.eng.exec_fail = lambda src: "State" in src.read_text()
        out = X.run(self.root, "two-closes", confirm=r["token"])
        self.assertEqual(out["stopped"], "execution-failed"); self.assertEqual(out["new_pinets_attempts"], 1)

    def test_two_closes_rules(self):
        N = None
        spread = [N, N, 1, 0, 2, 3, -1, 2, -1, -2, -3, 0, -1, 1, 1]
        st = X.two_closes_state(spread)
        self.assertEqual(st, [0, 0, 0, 0, 0, 1, 1, 1, 1, -1, -1, -1, -1, -1, 1])
        acc = X.acceptances(st)
        self.assertEqual([(a["bar"], a["kind"], a["first_close_bar"], a["second_close_bar"]) for a in acc],
                         [(5, "first_position", 4, 5), (9, "change", 8, 9), (14, "change", 13, 14)])

    def test_trend_measures_and_the_start_lag_proposition(self):
        T, n = 240, 300
        s = {"measure": "lag", "regimes_by_construction": [{"kind": "range", "from": 0, "to": 239}, {"kind": "trend", "from": T, "to": n - 1, "direction": "up"}]}
        p = {"measures": {"warm_up_bars": 180, "confirm_bars": 10, "trend_onset_bar": T, "min_regime_share": 0.6}, "regime_rule": {"window": 30, "range_max": 0.2, "trend_min": 0.35}}
        spread = [-1.0] * n
        spread[242] = 1.0                       # a one-bar poke the variant ignores
        for i in range(250, n):
            spread[i] = 1.0
        st = X.two_closes_state(spread)
        lag = {"reference": X.measure_lag(s, [10000] * n, {"reference": spread}, p)["reference"],
               "variant": X.measure_lag(s, [10000] * n, {"variant": st}, p)["variant"]}
        m = X.measure_two_closes(s, [10000] * n, spread, st, p, lag)["trend"]
        self.assertEqual((m["first_passage"]["reference"]["bar"], m["first_passage"]["variant"]["bar"]), (242, 251))
        self.assertEqual(m["first_passage_difference"], 9)                  # beyond the mechanical bar: kept
        self.assertEqual((m["run"]["reference"]["start_bar"], m["run"]["variant"]["start_bar"]), (250, 251))
        self.assertEqual((m["start_lag_difference"], m["start_lag_proposition"]), (1, "holds"))
        self.assertEqual([(a["first_close_bar"], a["second_close_bar"], a["with_trend"]) for a in m["accepted_after_onset"]], [(250, 251, True)])


class SummaryWording(unittest.TestCase):
    def test_a_run_status_is_followed_by_its_named_bars(self):
        self.assertEqual(X._run_text({"status": "confirmed", "start_bar": 250, "confirmation_bar": 259}, True),
                         "confirmée (début 250, confirmation 259)")
        self.assertEqual(X._run_text({"status": "already_oriented", "oriented_since_bar": 215}, True), "déjà orientée depuis la bougie 215")
        self.assertEqual(X._run_text({"status": "never_confirmed"}, True), "jamais confirmé")
        self.assertEqual(X._dec(10.3571, True), "10,36")


if __name__ == "__main__":
    unittest.main()
