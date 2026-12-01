# SPDX-License-Identifier: Apache-2.0
"""H1: `local-test trace --run-id --series` — which Pine call of the computed revision produced a series, read
from one run's own files (report, verified annex, verified source copy). Small synthetic runs; the annex reader is
replaced by a stand-in where the test needs it; no program is started."""
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import annex_reader, local_test, trace as T

RSI = '//@version=6\nindicator("Ref Pane RSI", overlay=false)\nplot(ta.rsi(close, 14), title="RSI", color=color.purple)\nhline(70, "Upper", color=color.red)\nhline(30, "Lower", color=color.green)\n'
C02 = ('//@version=6\nindicator("Two lines", overlay = true)\nfastLen = input.int(12, "Fast length")\nfast = ta.sma(close, fastLen)\n'
       'slow = ta.sma(close, 100)\nplot(fast, "Line", color = color.blue)\nplot(slow, "Line", color = color.gray)\n')
N6 = '//@version=6\nindicator("Untitled", overlay = true)\nfastLen = input.int(10, "Fast")\nplot(ta.ema(close, fastLen))\nplot(ta.ema(close, 55))\n'
SERIES = {"rsi": [("RSI", "RSI", "#0", "line"), ("Upper", "Upper", "#1", "hline"), ("Lower", "Lower", "#2", "hline")],
          "c02": [("Line", "Line", "#0", "line"), ("Line#1", "Line", "#1", "line")],
          "n6": [("#0", "#0", "#0", "line"), ("#1", "#1", "#1", "line")]}


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Trace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.p = mock.patch.object(local_test, "check", side_effect=lambda root, d: {"ok": (Path(d) / "graphics.json").is_file(),
                                                                                     "code": None if (Path(d) / "graphics.json").is_file() else "MISSING",
                                                                                     "detail": None})
        self.p.start()

    def tearDown(self):
        self.p.stop(); self.tmp.cleanup()

    def run_dir(self, case, src, name="Script.pine", run_id="pexec-1", folder=None):
        d = self.root / (folder or case); d.mkdir()
        (d / name).write_text(src)
        plots = {k: [{"t": 0, "v": 50.0 + i} for i in range(3)] for k, _, _, kind in SERIES[case] if kind != "hline"}
        norm = {"schema": "pws-pinets-norm-v2", "plots": plots, "alerts": [], "warnings": [], "internal_keys_present": []}
        rep = {"schema": "pws-pinets-run-v1", "run_id": run_id, "timestamp": "2026-11-29T00:00:00Z",
               "source_sha256": sha(src.encode()), "dataset_sha256": "d" * 64, "dataset_descriptor": {}, "configuration": {},
               "capabilities_used": {}, "pinets_version": "0.13.1", "executor_fingerprint": "e" * 64,
               "normalization_schema": "pws-pinets-norm-v2", "execution_status": "PINETS_EXECUTION_PASS",
               "normalized": norm, "normalized_payload_sha256": annex_reader.payload_sha256(norm)}
        (d / "run.json").write_text(json.dumps(rep))
        (d / "graphics.json").write_text(json.dumps({"series": [{"key": k, "title": t, "callsite": c, "kind": kind, "options": {}, "points": []}
                                                               for k, t, c, kind in SERIES[case]], "drawings": {}}))
        (d / "local-test.json").write_text(json.dumps({"source_snapshot": name}))
        return d

    def test_rsi_is_established_at_line_3_from_the_run_copy(self):
        d = self.run_dir("rsi", RSI, "Ref Pane RSI.pine")
        (self.root / "scripts").mkdir(); (self.root / "scripts" / "Ref Pane RSI.pine").write_text(RSI.replace('"RSI"', '"Changed"'))
        r = T.trace(self.root, d, "RSI", lang="fr")
        self.assertEqual(r["status"], "established")
        self.assertEqual((r["call"]["line"], r["call"]["text"]), (3, 'plot(ta.rsi(close, 14), title="RSI", color=color.purple)'))
        self.assertEqual(r["run"]["revision_sha256"], sha(RSI.encode()))
        self.assertTrue(r["source_copy"]["matches_report"])
        self.assertEqual(r["series"], {"key": "RSI", "title": "RSI", "kind": "line", "callsite": "#0", "color": None})
        self.assertIn("Lien établi", r["reading"]); self.assertEqual((r["pinets_calculations"], r["node_calls"]), (0, 0))
        self.assertEqual(T.trace(self.root, d, "Upper")["call"]["line"], 4)

    def test_duplicate_titles_leave_both_lines_candidate(self):
        d = self.run_dir("c02", C02)
        for key in ("Line#1", "Line"):
            r = T.trace(self.root, d, key, lang="fr")
            self.assertEqual(r["status"], "ambiguous", key)
            self.assertEqual([c["line"] for c in r["candidates"]], [6, 7])
            self.assertNotIn("call", r)
        self.assertEqual(r["hints"]["callsite"], "#0")
        self.assertIn("ne suffisent pas à choisir une ligne", r["reading"])

    def test_untitled_outputs_leave_both_lines_candidate(self):
        d = self.run_dir("n6", N6)
        r = T.trace(self.root, d, "#0")
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual([c["line"] for c in r["candidates"]], [4, 5])
        self.assertIn("made by the engine", r["why"][0]); self.assertEqual(r["hints"]["engine_name"], "#0")

    def test_a_divergent_source_copy_attributes_no_line(self):
        d = self.run_dir("rsi", RSI, "Ref Pane RSI.pine")
        (d / "Ref Pane RSI.pine").write_text(RSI + "// edited\n")
        r = T.trace(self.root, d, "RSI")
        self.assertEqual(r["status"], "unverifiable")
        self.assertNotIn("call", r); self.assertNotIn("candidates", r)
        self.assertIn("differs from the report's source_sha256", r["why"][0])

    def test_missing_proofs_are_named(self):
        d = self.run_dir("rsi", RSI, "Ref Pane RSI.pine")
        (d / "Ref Pane RSI.pine").unlink()
        self.assertIn("no source copy in the run folder", T.trace(self.root, d, "RSI")["why"][0])
        d2 = self.run_dir("c02", C02); (d2 / "local-test.json").unlink(); (d2 / "Other.pine").write_text(C02)
        self.assertIn("several .pine files", T.trace(self.root, d2, "Line")["why"][0])
        d3 = self.run_dir("n6", N6); (d3 / "graphics.json").unlink()
        self.assertIn("fails the reader contract v1 [MISSING]", T.trace(self.root, d3, "#0")["why"][0])
        r = T.trace(self.root, self.run_dir_again(), "Nope")
        self.assertIn("no series 'Nope' in this run (annex keys: RSI, Upper, Lower)", r["why"][0])
        (self.root / "empty").mkdir()
        self.assertIn("the run report is missing or malformed", T.trace(self.root, self.root / "empty", "RSI")["why"][0])

    def run_dir_again(self):
        return self.run_dir("rsi", RSI, "Ref Pane RSI.pine", folder="rsi-2")

    def test_a_restored_copy_is_said_to_be_restored(self):
        d = self.run_dir("n6", N6, "after.pine")
        (d / "restored-source.json").write_text(json.dumps({"file": "after.pine", "from": "docs/.../after.pine", "sha256": sha(N6.encode())}))
        self.assertEqual(T.trace(self.root, d, "#1")["source_copy"]["restored"]["from"], "docs/.../after.pine")

    def test_the_observation_is_attached_only_for_its_run_series_and_bar(self):
        d = self.run_dir("rsi", RSI, "Ref Pane RSI.pine")
        obs = self.root / "obs.jsonl"
        rec = {"status": "observed", "run_id": "pexec-1", "series": "RSI", "bar": 2, "vela_event_value": 52.0, "datawindow": "52.00", "pane": "pane-pws-work"}
        obs.write_text("\n".join(json.dumps(x) for x in (rec, dict(rec, run_id="pexec-other"), dict(rec, bar=1, status="not observed: timeout"))))
        o = T.trace(self.root, d, "RSI", bar=2, observation=obs, lang="fr")["observation"]
        self.assertEqual((o["status"], o["vela_event_value"], o["datawindow_text"], o["report_value"], o["event_equals_report"], o["earlier"]),
                         ("attached", 52.0, "52.00", 52.0, True, True))
        self.assertIn("Observation antérieure", o["reading"]); self.assertIn("aucun navigateur ouvert", o["reading"])
        self.assertEqual(T.trace(self.root, d, "RSI", bar=1, observation=obs)["observation"]["status"], "not_attached")
        self.assertEqual(T.trace(self.root, d, "RSI", observation=obs)["observation"]["status"], "not_attached")
        self.assertEqual(T.trace(self.root, d, "Upper", bar=2, observation=obs)["observation"]["status"], "none")
        r = T.trace(self.root, d, "RSI")
        self.assertEqual((r["status"], r["observation"]["status"]), ("established", "none"))

    def test_no_program_is_started(self):
        d = self.run_dir("c02", C02)
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no program")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no program")):
            self.assertEqual(T.trace(self.root, d, "Line#1")["status"], "ambiguous")


if __name__ == "__main__":
    unittest.main()
