# SPDX-License-Identifier: Apache-2.0
"""Phase I closure: the 'refuted hypothesis' path of the two-closes experiment, end to end on the stand-in engine
(no PineTS, no Node).

FIXTURE (test only, not a research series): the reserved range series is replaced by `S1-FIXTURE-EQ`, built from
the same generator inputs as the development series S1-102 (pws-regime-ohlcv-v1, seed 102, one range segment of 480
bars), where the real campaign 20261130T011525Z-934e8653 measured an equality (15 -> 15 flips on 266 admissible bars,
every variant flip one bar after a reference flip). The seed check would rightly replace a seed already used, so the
test keeps it for this fixture only and says so in the plan entry. Everything else is the normal code: plan, run,
flips, verdicts, archive and `experiment archived`. The real archive and its criteria are not touched."""
import json
import shutil
from pathlib import Path
from unittest import mock

from tools.pws_workspace import experiment as X
from tools.tests.test_experiment_two_closes import TwoCloses

FIXTURE = "S1-FIXTURE-EQ"
# S1-102 in the real archive 20261130T011525Z-934e8653 (PineTS, verified by the Python recomputation)
S1_102_REF = [181, 190, 236, 258, 276, 314, 329, 332, 335, 339, 343, 358, 373, 416, 477]
S1_102_VAR = [b + 1 for b in S1_102_REF]


class RefutedOnReserved(TwoCloses):
    def setUp(self):
        super().setUp()
        d = self.defn
        for s in d["series"]:
            if s["id"] == "S1-R301":
                s["id"] = FIXTURE
                s["spec"] = dict(s["spec"], seed=102)
        d["hypotheses"]["range"]["participating"]["reserved"] = [FIXTURE]
        real_check = X.seed_check

        def keep_fixture_seed(defn):
            check, seeds = real_check(defn)
            for e in check["reserved"]:
                if e["series"] == FIXTURE:
                    e.update(seed=102, fixture="test fixture: same generator inputs as S1-102, seed kept on purpose")
                    e.pop("replaced", None)
            seeds[FIXTURE] = 102
            return check, seeds

        p = mock.patch.object(X, "seed_check", side_effect=keep_fixture_seed)
        p.start(); self.patches.append(p)

    def _fixture_row(self, phase_result):
        return next(x for x in phase_result["two_closes"]["range"]["participating"] if x["series"] == FIXTURE)

    def test_a_reserved_equality_is_refuted_and_kept_through_the_archive(self):
        r = X.plan(self.root, "two-closes", "fr")
        self.assertTrue(r["ok"], r)
        p = json.loads((Path(r["experiment_dir"]) / "plan.json").read_text())
        fx = next(s for s in p["series"] if s["id"] == FIXTURE)
        s102 = next(s for s in p["series"] if s["id"] == "S1-102")
        self.assertEqual((fx["seed"], fx["sha256"]), (102, s102["sha256"]))     # the fixture is S1-102's candles
        self.assertIn("fixture", next(e for e in p["seed_check"]["reserved"] if e["series"] == FIXTURE))
        out = X.run(self.root, "two-closes", confirm=r["token"], lang="fr")
        self.assertIsNone(out["stopped"])
        self.assertEqual(len(self.eng.calls) - self.calls0, 14)
        res = X.result(self.root, "two-closes", lang="fr")

        # the normal code computes the flips: reserved fixture = equality, explained bar by bar
        dev, rsv = res["development"]["result"], res["reserved"]["result"]
        fxr = self._fixture_row(rsv)
        self.assertEqual(fxr["outcome"], "equality")
        self.assertEqual((fxr["admissible_bars"], fxr["reference"]["flips"], fxr["variant"]["flips"]), (266, 15, 15))
        self.assertEqual(fxr["reference"]["flip_bars"], S1_102_REF)
        self.assertEqual(fxr["variant"]["flip_bars"], S1_102_VAR)                # each one bar later: nothing filtered
        self.assertEqual([c["second_close_bar"] for c in fxr["variant_changes"]], S1_102_VAR)
        self.assertEqual([c["first_close_bar"] for c in fxr["variant_changes"]], S1_102_REF)
        row = next(x for x in rsv["series"] if x["series"] == FIXTURE)
        self.assertTrue(row["independent_check"]["verified"])
        self.assertEqual(rsv["two_closes"]["range"]["verdict"], "equality")
        self.assertEqual(dev["two_closes"]["range"]["verdict"], "mixed")

        # the verdict and the unfavourable case
        h = res["hypotheses"]["range"]
        self.assertEqual((h["status"], h["development_verdict"], h["reserved_verdict"]), ("refuted_on_reserved", "mixed", "equality"))
        self.assertEqual(h["reserved_total"]["relative_reduction"], 0.0)
        self.assertIn({"series": FIXTURE, "measure": "range_flips", "outcome": "equality", "control": False},
                      res["hypotheses"]["unfavourable_to_variant"]["reserved"])

        # the summary says it is refuted on the reserved series, with the counts
        summ = res["summary"]
        self.assertEqual(summ[0], "Hypothèse latérale : réfutée sur la série réservée (développement : mixte ; réserve : égalité).")
        self.assertIn("  %s : 15 → 15 basculements sur 266 bougies admissibles (5,64 → 5,64 pour 100), réduction relative 0,0 %% : égalité." % FIXTURE, summ)
        self.assertIn("%s (basculements en latéral)" % FIXTURE, summ[-1])
        self.assertNotIn("soutenue", " ".join(summ)); self.assertNotIn("non établie (développement", summ[0])

        # the archive alone gives back the same facts and verdict
        d = Path(r["experiment_dir"])
        shutil.rmtree(self.root / X.RUNTIME)
        n = (len(self.eng.calls), len(self.eng.node))
        a = X.archived(self.root, "two-closes", d.name, "fr")
        self.assertTrue(a["ok"], a); self.assertTrue(a["measures_follow_from_archived_values"]); self.assertEqual(a["mismatches"], [])
        self.assertEqual((len(self.eng.calls), len(self.eng.node)), n)
        self.assertEqual(a["hypotheses_status"]["range"]["status"], "refuted_on_reserved")
        self.assertEqual(a["hypotheses_status"], json.loads(json.dumps(res["hypotheses"])))
        A = json.loads((self.root / a["archive_dir"] / "ARCHIVE.json").read_text())
        afx = next(x for x in A["reserved_result"]["two_closes"]["range"]["participating"] if x["series"] == FIXTURE)
        self.assertEqual((afx["reference"]["flip_bars"], afx["variant"]["flip_bars"], afx["outcome"]), (S1_102_REF, S1_102_VAR, "equality"))
        self.assertEqual(a["summary"][0], summ[0])
        self.assertIn(FIXTURE, json.dumps(a["hypotheses_status"]["unfavourable_to_variant"]["reserved"]))


# only the fixture case runs here: the inherited tests of the real definition run in their own module
for _name in [n for n in dir(TwoCloses) if n.startswith("test_")]:
    setattr(RefutedOnReserved, _name, None)
del TwoCloses

if __name__ == "__main__":
    import unittest
    unittest.main()
