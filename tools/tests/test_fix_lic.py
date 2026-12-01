# SPDX-License-Identifier: Apache-2.0
"""Licences, documentation, installation and update notes: every SPDX-tagged adapter file cited in the
licensing documents, the Vela attribution requirement recorded as a fact with its open decision (documents,
`vela guide` state and plan), the Vela provenance cited as an installation record, menu paths and
pagination described as the tooling generates them, the npm cache of component preparation kept inside the
installation, an absent engine explained in the `error` field of a direct run, a same-version package whose
content differs stated as such in the update plan, and the confidentiality rule of research.
No network, no PineTS computation: npm and the engine are replaced by fakes (an empty lockfile for npm)."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.pws_workspace import (components, core, distribution, i18n, local_test, menu, pinets_guide, update,
                                 update_guide, version)
from tools.pws_workspace import vela_guide as V
from tools.tests.test_upgrade import _install
from tools.tests.test_vela_guide import DTS_OK, _tree

ROOT = core.workspace_root()
PINE_EXEC = ROOT / "tools" / "pine_exec"
NOTICE_SRC = ROOT / "docs" / "licensing" / "PWS_NOTICE.md"
LICENSING = ROOT / "docs" / "licensing" / "LICENSING.md"
THIRD_PARTY = ROOT / "docs" / "licensing" / "THIRD_PARTY_NOTICES.md"
SPDX_RE = re.compile(r"SPDX-License-Identifier:\s*(\S+)")
VELA_NOTICE = ("Vela\nCopyright (c) 2026 Example Vendor\n\nATTRIBUTION REQUIREMENT\n\n"
               "Any product that displays charts rendered by this software must show a visible attribution.\n")


def _text(path):
    return Path(path).read_text(encoding="utf-8")


def _flat(text):
    """Markdown text with line breaks folded to single spaces (sentences wrap across lines)."""
    return re.sub(r"\s+", " ", text)


def _spdx_tagged(base):
    """{relative path: SPDX identifier} of the files under `base` (node_modules excluded) whose first five
    lines carry an SPDX identifier."""
    out = {}
    for p in sorted(Path(base).rglob("*")):
        if not p.is_file() or "node_modules" in p.parts:
            continue
        try:
            head = p.read_text(encoding="utf-8").splitlines()[:5]
        except (UnicodeDecodeError, OSError):
            continue
        for line in head:
            m = SPDX_RE.search(line)
            if m:
                out[p.relative_to(ROOT).as_posix()] = m.group(1)
                break
    return out


class LicenceDocuments(unittest.TestCase):
    def test_every_spdx_tagged_file_of_the_adapter_folder_is_cited_in_the_three_licensing_documents(self):
        tagged = _spdx_tagged(PINE_EXEC)
        self.assertIn("tools/pine_exec/graphics.mjs", tagged)
        docs = {"NOTICE": _flat(_text(NOTICE_SRC)), "LICENSING.md": _flat(_text(LICENSING)),
                "THIRD_PARTY_NOTICES.md": _flat(_text(THIRD_PARTY))}
        for rel, spdx in tagged.items():
            name = Path(rel).name
            for doc, text in docs.items():
                self.assertIn(name, text, "%s (%s) is not cited in %s" % (rel, spdx, doc))
        # NOTICE: every AGPL-tagged file is in the AGPL paragraph (an unlisted component is Apache-2.0)
        agpl = _flat(_text(NOTICE_SRC)).split("the PineTS thin adapter", 1)[1].split("The adapter loads", 1)[0]
        for rel, spdx in tagged.items():
            if spdx == "AGPL-3.0-only":
                self.assertIn(Path(rel).name, agpl, rel)

    def test_vela_attribution_requirement_is_recorded_as_a_fact_and_an_open_decision(self):
        for path in (LICENSING, THIRD_PARTY):
            text = _flat(_text(path))
            self.assertIn("ATTRIBUTION REQUIREMENT", text, path.name)
            self.assertIn("velacharts.dev", text, path.name)
            self.assertIn("holder", text, path.name)
            self.assertRegex(text, r"(?i)open decision|decision of the holder|holder's decision", path.name)
        skill = _flat(_text(ROOT / ".claude" / "skills" / "vela-tools" / "SKILL.md"))
        self.assertIn("ATTRIBUTION REQUIREMENT", skill)

    def test_vela_provenance_is_cited_as_a_record_written_at_installation(self):
        text = _flat(_text(THIRD_PARTY))
        for m in re.finditer(r"tools/vela_view/PROVENANCE\.json", text):
            around = text[max(0, m.start() - 200):m.end() + 200]
            self.assertRegex(around, r"written .{0,80}install", around)
            self.assertIn("not shipped", around)


class VelaGuideNotice(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pws vela notice "))
        self.vv = _tree(self.root, "0.10.13", bundle=b"var Vela=1;// 0.10.13")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_state_reports_the_attribution_requirement_of_the_installed_notice(self):
        (self.vv / "node_modules" / "@luxalgo" / "vela" / "NOTICE").write_text(VELA_NOTICE, encoding="utf-8")
        for lang in ("en", "fr"):
            st = V.state(self.root, lang)
            self.assertTrue(st["identity"]["notice"]["attribution_requirement"])
            self.assertIn("ATTRIBUTION REQUIREMENT", st["summary"]["text"])
            self.assertIn("LICENSING.md", st["summary"]["text"])

    def test_state_without_notice_says_so_and_never_claims_a_requirement(self):
        st = V.state(self.root, "en")
        self.assertEqual(st["identity"]["notice"], {"present": False, "attribution_requirement": None, "sha256": None})
        self.assertNotIn("ATTRIBUTION REQUIREMENT", st["summary"]["text"])


def _tarball(path, version, bundle, notice=None):
    """A minimal npm archive of the Vela package (package/…)."""
    members = {"package/package.json": json.dumps({"name": V.PKG, "version": version, "license": "Apache-2.0"}).encode(),
               "package/" + V.BUNDLE_IN_PKG: bundle, "package/LICENSE": b"Apache License 2.0\n"}
    if notice is not None:
        members["package/NOTICE"] = notice.encode()
    with tarfile.open(str(path), "w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name); info.size = len(data); tf.addfile(info, io.BytesIO(data))
    return pinets_guide._sri_sha512(path)


class VelaPlanNotice(unittest.TestCase):
    """The update plan states the NOTICE of the target archive (prepare stage, npm replaced by a fake)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pws vela plan "))
        self.src = Path(tempfile.mkdtemp(prefix="pws-vela-archives-"))
        self.work = Path(tempfile.mkdtemp(prefix="pws-vela-plan-"))
        self.cur_bundle, self.tgt_bundle = b"var Vela=1;// 0.10.13", b"var Vela=2;// 0.10.14"
        self.sri = {"0.10.13": _tarball(self.src / "luxalgo-vela-0.10.13.tgz", "0.10.13", self.cur_bundle, VELA_NOTICE),
                    "0.10.14": _tarball(self.src / "luxalgo-vela-0.10.14.tgz", "0.10.14", self.tgt_bundle, VELA_NOTICE)}
        self.vv = _tree(self.root, "0.10.13", bundle=self.cur_bundle)
        lock = json.loads((self.vv / "package-lock.json").read_text())
        lock["packages"]["node_modules/" + V.PKG]["integrity"] = self.sri["0.10.13"]
        (self.vv / "package-lock.json").write_text(json.dumps(lock))
        (self.vv / "node_modules" / "@luxalgo" / "vela" / "NOTICE").write_text(VELA_NOTICE, encoding="utf-8")

    def tearDown(self):
        for d in (self.root, self.src, self.work):
            shutil.rmtree(d, ignore_errors=True)

    def _runner(self, cmd, cwd=None, env=None, timeout=None):
        if cmd[:2] == ["npm", "view"]:
            ver = cmd[2].rsplit("@", 1)[1]
            return 0, json.dumps({"dist.integrity": self.sri[ver], "license": "Apache-2.0"}), ""
        if cmd[:2] == ["npm", "pack"]:
            ver = cmd[2].rsplit("@", 1)[1]
            dest = Path(cmd[cmd.index("--pack-destination") + 1]); dest.mkdir(parents=True, exist_ok=True)
            name = "luxalgo-vela-%s.tgz" % ver
            shutil.copy2(str(self.src / name), str(dest / name))
            return 0, json.dumps([{"filename": "@luxalgo/vela-%s.tgz" % ver}]), ""
        if cmd[:2] == ["npm", "install"]:
            (Path(cwd) / "package-lock.json").write_text(json.dumps({"packages": {"": {}, "node_modules/" + V.PKG: {
                "version": "0.10.14", "integrity": self.sri["0.10.14"], "license": "Apache-2.0"}}}))
            return 0, "", ""
        if cmd[:2] == ["npm", "ci"]:
            pkg = Path(cwd) / "node_modules" / "@luxalgo" / "vela"
            (pkg / "dist").mkdir(parents=True, exist_ok=True)
            (pkg / "package.json").write_text(json.dumps({"name": V.PKG, "version": "0.10.14", "license": "Apache-2.0"}))
            (pkg / "dist" / "vela.global.min.js").write_bytes(self.tgt_bundle)
            (pkg / "dist" / "index.d.ts").write_text(DTS_OK)
            return 0, "", ""
        raise AssertionError(cmd)

    def test_update_plan_states_the_notice_of_the_target_archive(self):
        out = V.prepare(self.root, target="0.10.14", lang="en", dest=self.work / "dl", runner=self._runner)
        self.assertEqual(out["problems"], [])
        plan = out["plan"]
        self.assertTrue(plan["target"]["notice"]["attribution_requirement"])
        self.assertFalse(plan["target"]["notice_changed"])
        self.assertIn("ATTRIBUTION REQUIREMENT", out["summary"]["text"])


class MenuDocumentation(unittest.TestCase):
    def test_operations_new_product_path_is_the_generated_menu_path(self):
        text = _text(ROOT / "docs" / "architecture" / "OPERATIONS.md")
        fr = "/pws → %s → %s" % (i18n.t("menu.develop", "fr"), i18n.t("menu.develop.new", "fr"))
        en = "%s → %s" % (i18n.t("menu.develop", "en"), i18n.t("menu.develop.new", "en"))
        self.assertIn(fr, text)
        self.assertIn(en, text)
        self.assertNotIn("/pws → %s`" % i18n.t("menu.develop.new", "fr"), text)

    def test_script_screens_are_described_as_the_tooling_paginates_them(self):
        nodes = [{"id": "s%d" % i, "label": "s%d" % i} for i in range(6)]
        screens = menu.paginate(nodes, "fr")
        counts = [len([n for n in s if n["id"].startswith("s")]) for s in screens]
        self.assertEqual(counts, [2, 2, 2])                       # continued screens: 2; last: up to 3
        self.assertEqual([len(s) for s in screens], [4, 4, 3])
        self.assertEqual([len([n for n in s if n["id"].startswith("s")]) for s in menu.paginate(nodes[:5], "fr")], [2, 3])
        for rel in (".claude/skills/pws/SKILL.md", ".claude/skills/pws/MENU.md"):
            text = _text(ROOT / rel)
            self.assertNotIn("quatre par écran", text, rel)
            self.assertIn("deux scripts par écran continué", text, rel)
            self.assertIn("jusqu'à trois sur le dernier", text, rel)

    def test_pine_tools_cites_the_generated_vela_label(self):
        text = _text(ROOT / ".claude" / "skills" / "pine-tools" / "SKILL.md")
        path = "%s → %s → %s" % (i18n.t("menu.maintenance", "fr"), i18n.t("menu.maintenance.tools", "fr"),
                                 i18n.t("menu.tools.vela", "fr"))
        self.assertIn(path, text)
        self.assertNotIn("→ Vela`", text)


class NpmCacheInsideTheInstallation(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pws npm cache "))
        self.home = Path(tempfile.mkdtemp(prefix="pws-home-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True); shutil.rmtree(self.home, ignore_errors=True)

    def test_component_preparation_points_npm_at_a_cache_inside_the_installation(self):
        seen = []
        components._npm_ci(self.root, "tools/pine_exec", lambda cmd, cwd, timeout=900: seen.append(cmd) or (0, "", ""))
        cmd = seen[0]
        self.assertIn("--cache", cmd)
        cache = Path(cmd[cmd.index("--cache") + 1])
        self.assertTrue(core.is_within(self.root, cache), cache)
        self.assertIn("--ignore-scripts", cmd)

    @unittest.skipUnless(shutil.which("npm"), "npm not installed")
    def test_real_npm_writes_nothing_in_the_home_folder(self):
        pe = self.root / "tools" / "pine_exec"; pe.mkdir(parents=True)
        (pe / "package.json").write_text(json.dumps({"name": "fixture", "version": "1.0.0", "private": True}))
        (pe / "package-lock.json").write_text(json.dumps({"name": "fixture", "version": "1.0.0", "lockfileVersion": 3,
                                                          "requires": True, "packages": {"": {"name": "fixture", "version": "1.0.0"}}}))
        env = {k: v for k, v in os.environ.items() if not k.lower().startswith("npm_config_")}
        env["HOME"] = str(self.home)
        with mock.patch.dict(os.environ, env, clear=True):
            rc, so, se = components._npm_ci(self.root, "tools/pine_exec", None)
        self.assertEqual(rc, 0, se)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [])
        self.assertTrue((self.root / components.NPM_CACHE).is_dir())

    def test_install_guide_states_what_is_written_outside_the_installation(self):
        text = _flat(_text(ROOT / "INSTALL.md"))
        self.assertIn(".claude/runtime/npm-cache", text)
        self.assertIn("--no-record", text)
        self.assertIn("XDG_CONFIG_HOME", text)


class EngineAbsentDirectRun(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pws no engine "))
        (self.root / "tools" / "pine_exec").mkdir(parents=True)
        self.src = self.root / "My.pine"; self.src.write_text("//@version=6\nindicator('x')\nplot(close)\n")
        self.ds = self.root / "ds.json"; self.ds.write_text("{}")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_error_carries_the_reason_and_the_repair_with_ignore_scripts(self):
        proc = subprocess.CompletedProcess([], 3, "", "pine_exec: node_modules missing — run `npm ci` in tools/pine_exec")
        with mock.patch.object(local_test, "_product", return_value={"source": str(self.src), "script_kind": "indicator"}), \
                mock.patch.object(local_test.subprocess, "run", return_value=proc), \
                mock.patch.object(local_test.shutil, "which", return_value="/usr/bin/node"):
            for lang in ("en", "fr"):
                r = local_test.run(self.root, "x", self.ds, False, lang)
                self.assertFalse(r["ok"])
                self.assertIsNotNone(r["error"])
                self.assertIn("npm ci --ignore-scripts", r["error"])
                self.assertIn("tools/pine_exec", r["error"])
                self.assertEqual(r["engine_state"], "no-engine")


class SameVersionPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.pkg1, cls.pkg3 = base / "pkg v1", base / "pkg same"
        r = distribution.build(ROOT, cls.pkg1)
        assert r["ok"], r
        shutil.copytree(str(cls.pkg1), str(cls.pkg3))
        skill = cls.pkg3 / ".claude" / "skills" / "pine-docs" / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "\nOther content, same number.\n", encoding="utf-8")
        distribution.write_marker(cls.pkg3, version.WORKSPACE_VERSION,
                                  extra={"source_commit": "fixture-commit-0001", "built_at": "2026-12-01T00:00:00Z"})
        cls.install = base / "My Pine Workspace"
        home = base / "isolated home"; home.mkdir()
        _install(cls.pkg1, cls.install, home)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_plan_states_the_same_number_the_differing_files_and_the_package_identity(self):
        p = update.plan(self.install, self.pkg3, write=False)
        self.assertEqual(p["direction"], "same-version")
        sv = p["same_version"]
        self.assertEqual((sv["version"], sv["files_differing"]), (version.WORKSPACE_VERSION, 1))
        self.assertEqual((sv["package_source_commit"], sv["package_built_at"]), ("fixture-commit-0001", "2026-12-01T00:00:00Z"))
        self.assertIn("same version number", sv["statement"])
        self.assertIn("installed version", sv["statement"])
        self.assertIn("fixture-commit-0001", sv["statement"])
        for lang in ("en", "fr"):
            text = update_guide.plan_summary(lang, dict(p, plan_file="x"))["text"]
            self.assertIn("fixture-commit-0001", text, lang)
            self.assertIn("2026-12-01T00:00:00Z", text, lang)

    def test_identical_package_or_other_version_has_no_same_version_statement(self):
        p = update.plan(self.install, self.pkg1, write=False)
        self.assertIsNone(p.get("same_version"))


class ResearchConfidentiality(unittest.TestCase):
    def test_research_rule_skill_and_agent_keep_closed_code_decisions_and_personal_data_out_of_searches(self):
        for rel in (".claude/rules/research.md", ".claude/skills/pine-research/SKILL.md",
                    ".claude/agents/pws-pine-researcher.md"):
            text = _flat(_text(ROOT / rel))
            for word in ("closed-source", "PRIVATE", "COMMERCIAL", "personal data", "web search"):
                self.assertIn(word, text, "%s: %s" % (rel, word))


if __name__ == "__main__":
    unittest.main()
