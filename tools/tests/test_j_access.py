# SPDX-License-Identifier: Apache-2.0
"""J: the four intentions reachable from /pws (four families, action first), the read-only consultation of decisions
(with the symbol's presence in today's registered source), the experiment catalogue (definitions and archives chosen
without an identifier) and the three assistance profiles (presentation only, rules unchanged)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import assist, config, decisions, experiment, i18n, menu, session
from tools.tests import helpers
from tools.tests.test_menu import find
from tools.tests.test_symbol_decisions import SymbolDecisions, SRC_10

ROOT = Path(__file__).resolve().parents[2]
I1 = ROOT / "docs/research/experiments/two-closes/20261130T011525Z-934e8653"
NO_PROCESS = AssertionError("no process may start")


def quiet():
    """Patches that make any program start fail the test."""
    return (mock.patch.object(subprocess, "run", side_effect=NO_PROCESS),
            mock.patch.object(subprocess, "Popen", side_effect=NO_PROCESS))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = helpers.make_workspace(self.tmp.name)
        helpers.configure(self.root, language="fr")

    def tearDown(self):
        self.tmp.cleanup()

    def archive(self, name="two-closes", exp_id="20261130T011525Z-934e8653", first_line="Hypothèse latérale : non établie."):
        d = self.root / "docs/research/experiments" / name / exp_id
        d.mkdir(parents=True)
        (d / "ARCHIVE.json").write_text(json.dumps({"archived_at": "2026-11-30T01:34:11Z",
                                                    "summary": {"fr": [first_line], "en": ["Range hypothesis."]}}))
        (d / "MANIFEST.sha256").write_text("")
        return d

    def tree(self, lang="fr"):
        st = session.session_status(self.root)
        return menu.build_menu(st, catalogue=experiment.catalogue(self.root, lang))


class FourFamilies(Base):
    def test_four_families_action_first_and_every_existing_action_reachable(self):
        helpers.make_product_v2(self.root, slug="solo")
        self.archive()
        m = self.tree()
        self.assertEqual([t["id"] for t in m["top"]], ["develop", "lab", "quality", "maintenance"])
        self.assertEqual([t["label"] for t in m["top"]],
                         ["Développement", "Recherche / laboratoire", "Qualité / publication", "Maintenance / configuration"])
        actions = {}

        def walk(nodes):
            for n in nodes:
                if n["kind"] == "action":
                    actions[n["id"]] = n["route"]
                for s in n.get("children") or []:
                    walk(s)
        walk(m["top"])
        routes = set(actions.values())
        for r in ("pine-develop", "pine-history", "pine-docs", "pine-new", "pine-onboard", "pine-research", "pine-local-test",
                  "tv-validate", "pine-review", "pine-audit", "pine-license", "pine-release", "pine-github", "project-doctor",
                  "command:session-status", "pine-maintenance"):
            self.assertIn(r, routes)
        for route in routes:                        # every routed skill exists
            if not route.startswith("command:"):
                self.assertTrue((ROOT / ".claude/skills" / route / "SKILL.md").is_file(), route)
        recall = find(m["top"], "develop.recall")
        self.assertEqual((recall["label"], recall["route"], recall["needs_script"], recall["read_only"]),
                         ("Retrouver une décision ou un jugement", "pine-history", True, True))
        self.assertEqual([o["id"] for o in find(m["top"], "develop")["children"][0]],
                         ["develop.modify", "develop.recall", "more", "back"])
        self.assertEqual([o["id"] for o in find(m["top"], "lab")["children"][0]],
                         ["lab.research", "lab.experiment", "lab.archive", "back"])

    def test_experiment_then_archive_chosen_after_the_action_without_identifier(self):
        self.archive()
        m = self.tree()
        exp = find(m["top"], "lab.experiment")
        self.assertEqual((exp["route"], exp["step"], exp["needs_experiment"], exp["needs_script"]),
                         ("pine-local-test", "plan", True, False))
        nodes = [o for s in m["experiment_screens"] for o in s if o["kind"] == "experiment"]
        self.assertEqual({o["name"] for o in nodes}, {"ema-spread", "two-closes"})
        tc = next(o for o in nodes if o["name"] == "two-closes")
        self.assertEqual(tc["budget"], {"planned": 14, "ceiling": 16})
        self.assertEqual(tc["budget_label"], "budget de la définition 14 calculs PineTS, plafond 16 ; le plan donne le budget réel")
        self.assertIn("deux clôtures consécutives", tc["description"])
        arc = find(m["top"], "lab.archive")
        self.assertEqual((arc["step"], arc["needs_archive"], arc["read_only"]), ("archived", True, True))
        a = [o for s in m["archive_screens"] for o in s if o["kind"] == "archive"]
        self.assertEqual([(o["name"], o["experiment_id"]) for o in a], [("two-closes", "20261130T011525Z-934e8653")])
        self.assertEqual(a[0]["label"], "EMA 10/30, signe du Spread / EMA 10/30, deux clôtures — archivée le 30/11/2026 01:34 UTC")
        self.assertEqual(a[0]["description"], "Hypothèse latérale : non établie.")
        self.assertEqual(m["choose_archive_label"], "Choisir l'expérience archivée")
        for screens in (m["experiment_screens"], m["archive_screens"]):
            for s in screens:
                self.assertLessEqual(len(s), menu.MAX_OPTIONS)
                self.assertEqual(s[-1]["id"], "back")
        self.assertTrue(all(0 < len(m["headers"][k]) <= menu.HEADER_MAX for k in ("experiment", "archive")))

    def test_no_archive_hides_the_reading_entry_with_its_reason(self):
        m = self.tree()
        self.assertIsNone(find(m["top"], "lab.archive"))
        lab = find(m["top"], "lab")
        self.assertIn({"id": "lab.archive", "reason": i18n.t("menu.na.no_archive", "fr")}, lab["hidden"])
        self.assertEqual(m["archive_screens"], [])
        self.assertIsNotNone(find(m["top"], "lab.experiment"))       # experiments need no registered script

    def test_catalogue_reads_files_only_and_reports_an_unreadable_archive(self):
        self.archive()
        bad = self.root / "docs/research/experiments/two-closes/20261201T000000Z-0000abcd"
        bad.mkdir(parents=True); (bad / "ARCHIVE.json").write_text("{not json")
        (self.root / "docs/research/experiments/two-closes/not-an-id").mkdir()
        p1, p2 = quiet()
        with p1, p2:
            c = experiment.catalogue(self.root, "fr")
        self.assertEqual((c["pinets_calculations"], c["node_calls"]), (0, 0))
        self.assertEqual([(a["experiment_id"], a["readable"]) for a in c["archives"]],
                         [("20261201T000000Z-0000abcd", False), ("20261130T011525Z-934e8653", True)])
        m = menu.build_menu(session.session_status(self.root), catalogue=c)
        self.assertEqual([o["experiment_id"] for s in m["archive_screens"] for o in s if o["kind"] == "archive"],
                         ["20261130T011525Z-934e8653"])          # an unreadable archive is never offered

    def test_cli_list_step_and_menu_carry_the_catalogue(self):
        self.archive()
        r = subprocess.run([sys.executable, "-m", "tools.pws_workspace", "--root", str(self.root), "local-test",
                            "experiment", "list"], cwd=str(ROOT), capture_output=True, text=True)
        out = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([a["experiment_id"] for a in out["archives"]], ["20261130T011525Z-934e8653"])
        r = subprocess.run([sys.executable, "-m", "tools.pws_workspace", "--root", str(self.root), "local-test",
                            "replay", "list"], cwd=str(ROOT), capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        r = subprocess.run([sys.executable, "-m", "tools.pws_workspace", "--root", str(self.root), "menu", "--json"],
                           cwd=str(ROOT), capture_output=True, text=True)
        m = json.loads(r.stdout)
        self.assertEqual(len([o for s in m["archive_screens"] for o in s if o["kind"] == "archive"]), 1)

    @unittest.skipUnless(I1.is_dir(), "private I1 archive not shipped (development repository only)")
    def test_real_i1_archive_is_listed_from_this_repository(self):
        c = experiment.catalogue(ROOT, "fr")
        a = next(x for x in c["archives"] if x["experiment_id"] == I1.name)
        self.assertEqual(a["first_line"], "Hypothèse latérale : non établie (développement : mixte ; réserve : réduction stricte).")
        self.assertTrue(a["manifest_present"])


class Profiles(Base):
    def test_default_is_adaptive_and_each_profile_is_selectable(self):
        st = session.session_status(self.root)
        self.assertEqual((st["assistance"]["profile"], st["assistance"]["source"]), ("adaptive", "default"))
        self.assertIn("Profil d'accompagnement : Adaptive (par défaut)", session._format_summary(st))
        node = find(menu.build_menu(st)["top"], "config.assist")
        self.assertEqual(node["route"], "command:config set assistance_profile")
        self.assertEqual([(c["value"], c["label"]) for c in node["choices"]],
                         [("essential", "Essential"), ("adaptive", "Adaptive (par défaut)"),
                          ("deep-engineering", "Deep Engineering")])
        self.assertTrue(all(c.get("description") for c in node["choices"]))
        for p in assist.PROFILES:
            self.assertTrue(config.set_value(self.root, "assistance_profile", p)["ok"])
            st = session.session_status(self.root)
            self.assertEqual((st["assistance"]["profile"], st["assistance"]["source"]), (p, "configured"))
            self.assertEqual(find(menu.build_menu(st)["top"], "config.assist")["current"], p)

    def test_invalid_value_is_refused_and_a_hand_edited_one_is_reported(self):
        r = config.set_value(self.root, "assistance_profile", "expert")
        self.assertFalse(r["ok"])
        raw = json.loads((self.root / "pws.config.json").read_text())
        raw["assistance_profile"] = "expert"
        (self.root / "pws.config.json").write_text(json.dumps(raw))
        st = session.session_status(self.root)
        self.assertEqual((st["assistance"]["profile"], st["assistance"]["source"], st["assistance"]["invalid_value"]),
                         ("adaptive", "invalid", "expert"))
        self.assertIn("assistance_profile must be one of", " ".join(st["config"]["problems"]))
        node = find(menu.build_menu(st)["top"], "config.assist")
        self.assertIsNone(node["keep_label"])
        self.assertIn("INVALIDE", node["current_label"])

    def test_a_profile_changes_no_route_no_budget_and_no_confirmation(self):
        helpers.make_product_v2(self.root, slug="solo")

        def strip(m):
            m = json.loads(json.dumps(m))
            cfg = find(m["top"], "config.assist")
            for k in ("current", "current_label", "keep_label", "choices"):
                cfg.pop(k, None)
            return m
        trees = {}
        for p in assist.PROFILES:
            config.set_value(self.root, "assistance_profile", p)
            trees[p] = strip(self.tree())
        self.assertEqual(trees["essential"], trees["adaptive"])
        self.assertEqual(trees["adaptive"], trees["deep-engineering"])
        g = {p: assist.guide(p, "fr") for p in assist.PROFILES}
        self.assertEqual(len({x["invariant"] for x in g.values()}), 1)
        self.assertEqual(len({json.dumps(x["controls"]) for x in g.values()}), 1)   # same costs whatever the profile
        self.assertEqual(len({x["presentation"] for x in g.values()}), 3)
        controls = {c["id"]: c for c in g["adaptive"]["controls"]}
        for k in ("review", "audit"):
            self.assertTrue(controls[k]["explicit_request"])
        for k in ("recall", "archived", "read", "impact", "guard"):
            self.assertEqual((controls[k]["pinets"], controls[k]["node"]), (0, 0))
        self.assertTrue(controls["experiment"]["confirmation"])


class SessionCost(Base):
    def test_status_counts_the_calculations_of_the_session_and_of_the_result_read(self):
        from tools.pws_workspace import live, local_test
        helpers.make_product_v2(self.root, slug="solo")
        wd = live.work_dir(self.root, "solo"); wd.mkdir(parents=True)
        (wd / "W.pine").write_text("//@version=6\nindicator('x')\nplot(close)\n")
        (self.root / live.SESSION).write_text(json.dumps({"slug": "solo", "work_source": str(wd / "W.pine"), "token": "t",
                                                          "started_at": "2026-11-30T09:26:45.507475Z"}))
        base = self.root / local_test.RUNTIME / "solo"
        for name in ("20261130T092000Z-00000001", "20261130T092645Z-00000002", "20261130T094451Z-00000003"):
            (base / name).mkdir(parents=True); (base / name / "run.json").write_text("{}")
        (base / "20261130T095000Z-00000004").mkdir()                    # no report: not a calculation
        res = {"run_id": "pexec-3", "revision_sha256": "r"}
        (wd / "latest.json").write_text(json.dumps({"result": res, "qualification": {"result": {"run_id": "pexec-3"},
                                                                                      "compare_runs": {"status": "x"}}}))
        c = live.status(self.root)["cost"]
        self.assertEqual((c["session_pinets_calculations"], c["this_result"]), (2, {"pinets_calculations": 1, "node_comparisons": 1}))
        (wd / "latest.json").write_text(json.dumps({"result": res, "qualification": {"result": {"run_id": "pexec-2"},
                                                                                      "compare_runs": {"status": "x"}}}))
        self.assertEqual(live.status(self.root)["cost"]["this_result"]["node_comparisons"], 0)   # another result's


class EngineAbsent(Base):
    def test_the_plan_offers_no_calculation_without_the_engine(self):
        from tools.pws_workspace import local_test
        helpers.make_product_v2(self.root, slug="solo")
        p = local_test.plan(self.root, "solo", "fr")
        self.assertEqual((p["actions"]["numeric"], p["actions"]["follow"], p["actions"]["inspect"], p["actions"]["engine_state"]),
                         (False, False, True, "no-engine"))
        self.assertIn("Moteur PineTS absent", " ".join(p["notes"]))
        pkg = self.root / "tools/pine_exec/node_modules/pinets"
        pkg.mkdir(parents=True); (pkg / "package.json").write_text("{}")
        with mock.patch.object(shutil, "which", return_value="/usr/bin/node"):
            self.assertEqual(local_test.plan(self.root, "solo", "fr")["actions"]["engine_state"], "ready")
        with mock.patch.object(shutil, "which", return_value=None):
            self.assertEqual(local_test.plan(self.root, "solo", "fr")["actions"]["numeric"], False)


class SourcePresence(SymbolDecisions):
    """`decision list --symbol` gives the symbol's presence in today's registered source apart from the decisions."""

    def source(self, text):
        f = self.root / "scripts/alpha/My Indicator.pine"
        f.write_text(text)

    def test_absent_present_and_built_in_are_told_apart_and_no_decision_is_kept(self):
        self.source('//@version=6\nindicator("A")\nplot(ta.rsi(close, 14), title="RSI")\n')
        r = self.listing("length")
        self.assertEqual(r["no_decision"], "no decision is recorded for alpha")
        self.assertIsNone(r["file"])
        src = r["symbol"]["in_registered_source"]
        self.assertEqual((src["state"], src["lines"], src["source"]), ("absent", [], "scripts/alpha/My Indicator.pine"))
        self.assertIn("does not appear in the code", src["reading"])
        src = self.listing("close")["symbol"]["in_registered_source"]
        self.assertEqual((src["state"], src["mentions"]), ("not-a-script-symbol", [3]))
        self.source(SRC_10)
        src = self.listing("length")["symbol"]["in_registered_source"]
        self.assertEqual(src["state"], "present")
        self.assertEqual([l["line"] for l in src["lines"]], [3, 4, 5, 6])         # the comment at line 8 is not code

    def test_with_a_recorded_decision_the_presence_stays_a_separate_fact(self):
        self.source(SRC_10)
        self.setup_three()
        r = self.listing("length")
        self.assertIsNone(r["no_decision"])
        self.assertEqual(len(r["symbol"]["linked"]), 1)
        self.assertEqual(r["symbol"]["in_registered_source"]["state"], "present")


class Instructions(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_consultation_skill_is_read_only_and_routed(self):
        s = self.read(".claude/skills/pine-history/SKILL.md")
        self.assertIn("name: pine-history", s)
        for cmd in ("decision list --slug <produit> --symbol <nom>", "local-test judgements --slug <produit>"):
            self.assertIn(cmd, s)
        self.assertIn("n'ouvre **jamais** de séance", s)
        self.assertIn("pine-history", self.read("CLAUDE.md"))
        self.assertIn("relève de pine-history", self.read(".claude/skills/pine-develop/SKILL.md"))

    def test_menu_skill_names_the_new_choices_and_the_stop_at_the_plan(self):
        s = self.read(".claude/skills/pws/SKILL.md")
        for k in ("needs_experiment", "needs_archive", "experiment_screens", "archive_screens", "ne jamais enchaîner sur `run`"):
            self.assertIn(k, s)
        lt = self.read(".claude/skills/pine-local-test/SKILL.md")
        self.assertIn("local-test experiment list", lt)
        self.assertIn("un choix dans le menu n'est jamais une confirmation", lt)

    def test_profiles_are_described_where_they_apply(self):
        for rel in (".claude/skills/pine-develop/SKILL.md", ".claude/skills/pine-history/SKILL.md",
                    ".claude/skills/pine-local-test/SKILL.md"):
            s = self.read(rel)
            for name in ("Essential", "Adaptive", "Deep Engineering"):
                self.assertIn(name, s, (rel, name))
        self.assertIn("demande explicite", self.read(".claude/skills/pine-develop/SKILL.md"))


if __name__ == "__main__":
    unittest.main()
