# SPDX-License-Identifier: Apache-2.0
"""Privacy of the GitHub export and of the distribution builder.

- personal-data patterns: Claude Code session paths, macOS temporary
  folders, e-mail addresses, and the building account read from the system
  account database rather than from the HOME folder name;
- the GitHub export plan scans every file it would retain with those
  patterns, for every destination kind;
- a PRIVATE or COMMERCIAL product whose source is declared public is
  signalled by the scan and needs an explicit confirmation before a public
  export;
- the closed-code fingerprint ignores whitespace;
- build-distribution reports and, from the CLI, refuses the uncommitted
  content of shipped files;
- the preview of the export shows the identity of the export commit.

Every personal-looking value is fictitious and BUILT at run time (this file
is shipped and scanned by the builder): no literal personal path, session
path, temporary folder or e-mail address of a non-reserved domain."""
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tools.pws_workspace import core, distribution, github, licensing, scan
from tools.tests import helpers
from tools.tests.test_github import FakeGitHub, _IsolatedGit, make_bare_with_main

ROOT = core.workspace_root()
AT = "@"
# fictitious values, assembled so that no literal of a personal form appears in this file
HOME_PATH = "/" + "Users" + "/fictperson/Documents/secret-project/free-a"
SESSION_PATH = "/private/tmp/claude-" + "501/" + "-" + "Users" + "-fictperson-Documents-x/scratchpad"
SESSION_DIR = "~/.claude/projects/" + "-" + "Users" + "-fictperson-Documents-pws"
TEMP_PRIVATE = "/private" + "/var/" + "folders/ab/xyz0123/T/tmp1"
TEMP_VAR = "/var/" + "folders/ab/xyz0123/T/"
EMAIL = "fict.person" + AT + "fictmail-nowhere.net"
CONTACT = "sales" + AT + "fict-vendor-nowhere.net"


def families(text, account="someacct", root=None, **kw):
    pats = distribution.personal_patterns(root or ROOT, account=account, **kw)
    hit = distribution.personal_hit(text, pats)
    return hit["family"] if hit else None


class TestPersonalDataFamilies(unittest.TestCase):
    """The builder's personal-data patterns (also used by the export)."""

    def test_claude_code_session_paths(self):
        self.assertEqual(families("work dir %s\n" % SESSION_PATH), "session-path")
        self.assertEqual(families("project folder %s\n" % SESSION_DIR), "session-path")
        self.assertEqual(families("on linux " + "-" + "home" + "-fictperson-src-pws\n"), "session-path")
        # ordinary hyphenated words are not session paths
        self.assertIsNone(families("the multi-Users-guide and the non-home-based-tests\n"))

    def test_macos_temporary_folders(self):
        self.assertEqual(families("tmp %s\n" % TEMP_PRIVATE), "temp-path")
        self.assertEqual(families("tmp %s\n" % TEMP_VAR), "temp-path")

    def test_any_email_address_except_reserved_domains_and_transports(self):
        self.assertEqual(families("write to %s\n" % EMAIL), "email")
        self.assertEqual(families("write to qa.test" + AT + "fictmail-nowhere.net\n"), "email")
        for not_personal in ("t" + AT + "example.invalid", "jane" + AT + "example.com", "a" + AT + "host.test",
                             "git" + AT + "github.com:owner/repo.git", "ssh://git" + AT + "github.com/o/r",
                             "https://someone:FAKE" + AT + "github.com/o/r.git",
                             "https://token" + AT + "github.com/o/r.git", "zz" + AT + "github.com:o/r"):
            self.assertIsNone(families("see %s here\n" % not_personal), not_personal)
        # the address the holder deliberately publishes is allowed where the caller says so
        self.assertIsNone(families("contact %s\n" % CONTACT, allowed_emails={CONTACT}))
        self.assertEqual(families("contact %s\n" % CONTACT), "email")

    def test_account_comes_from_the_account_database_not_from_home(self):
        fake = mock.Mock(pw_name="someacct")
        with mock.patch("pwd.getpwuid", return_value=fake), \
                mock.patch.object(Path, "home", return_value=Path("/" + "tmp") / "elsewhere" / "home"):
            self.assertEqual(distribution.system_account(), "someacct")
            pats = distribution.personal_patterns(ROOT)
        hit = distribution.personal_hit("copied from /Volumes/backup/someacct/notes\n", pats)
        self.assertEqual(hit and hit["family"], "account-trace")

    def test_the_core_distribution_stays_clean_with_the_new_families(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = distribution.build(ROOT, Path(tmp) / "pkg", account="agent")
            self.assertEqual(r["personal_pattern_hits"], [], r["personal_pattern_hits"])


class _ExportBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = helpers.make_workspace(self.tmp.name)
        helpers.configure(self.root)
        shutil.copytree(str(core.workspace_root() / licensing.TEMPLATES_REL),
                        str(self.root / licensing.TEMPLATES_REL))
        self.assertTrue(github.destination_add(self.root, "pub", "fict-owner/pub-repo", "public", "")["ok"])
        self.assertTrue(github.destination_add(self.root, "priv", "fict-owner/vault", "private", "")["ok"])

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, pdir, rel, text):
        p = pdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    @staticmethod
    def froms(plan):
        return sorted(i["from"] for i in plan["included"])

    @staticmethod
    def staged_text(plan):
        files = Path(plan["staging"]) / "files"
        return "\n".join(p.read_text(encoding="utf-8") for p in sorted(files.rglob("*")) if p.is_file())


class TestExportPersonalData(_ExportBase):
    """PRV-1: a file the plan would retain is scanned for personal data."""

    def test_free_public_product_documents_with_personal_data_are_excluded(self):
        pdir = helpers.make_product_v3(self.root, slug="free-a", profile="FREE")
        self.write(pdir, "README.md", "# Free A\nBuilt in %s\n" % HOME_PATH)
        self.write(pdir, "docs/USER_TUTORIAL.md", "# Tutorial\nQuestions: %s\n" % EMAIL)
        self.write(pdir, "release/CHANGELOG.md", "## 1.0.0\n- run from %s\n" % SESSION_PATH)
        self.write(pdir, "release/RELEASE_NOTES.md", "Notes\nscratch in %s\n" % TEMP_PRIVATE)
        self.write(pdir, "docs/CLEAN_TUTORIAL.md", "# Tutorial\nSee github.com/fict-owner/pub-repo for the "
                                                  "sources; alerts to you" + AT + "example.com.\n")
        expected = {"README.md": "personal-path", "docs/USER_TUTORIAL.md": "email",
                    "release/CHANGELOG.md": "session-path", "release/RELEASE_NOTES.md": "temp-path"}
        for dest in ("pub", "priv"):
            plan = github.export_plan(self.root, "free-a", dest)
            self.assertTrue(plan["ok"], plan)
            self.assertEqual(self.froms(plan), ["My Indicator.pine", "docs/CLEAN_TUTORIAL.md"], dest)
            why = {e["path"]: e["reason"] for e in plan["excluded"]}
            for rel, family in expected.items():
                self.assertIn("carries personal data (%s at line 2)" % family, why[rel], (dest, rel))
                self.assertTrue(any(w.startswith("%s excluded" % rel) for w in plan["warnings"]), (dest, rel))
            self.assertEqual(plan["personal_data_check"]["excluded"], sorted(expected), dest)
            staged = self.staged_text(plan)
            for value in (HOME_PATH, EMAIL, SESSION_PATH, TEMP_PRIVATE):
                self.assertNotIn(value, staged, dest)

    def test_private_product_changelog_with_personal_data_is_excluded_for_every_destination(self):
        pdir = helpers.make_product_v3(self.root, slug="priv-b", profile="PRIVATE")
        self.write(pdir, "release/CHANGELOG.md", "## 1.0.0\n- built in " + "/" + "Users" + "/fictperson/tmp/run, "
                                                 "mail %s\n" % EMAIL)
        self.write(pdir, "release/RELEASE_NOTES.md", "## 1.0.0\nNothing personal here.\n")
        for dest, retained in (("pub", ["release/RELEASE_NOTES.md"]),
                               ("priv", ["My Indicator.pine", "release/RELEASE_NOTES.md"])):
            plan = github.export_plan(self.root, "priv-b", dest)
            self.assertTrue(plan["ok"], plan)
            self.assertEqual(self.froms(plan), retained, dest)
            why = {e["path"]: e["reason"] for e in plan["excluded"]}
            self.assertIn("carries personal data (personal-path at line 2)", why["release/CHANGELOG.md"], dest)

    def test_source_with_personal_data_is_excluded_with_a_warning(self):
        body = "// support: %s\n" % EMAIL + helpers.MINIMAL_BODY
        helpers.make_product_v3(self.root, slug="free-src", profile="FREE", body=body)
        for dest in ("pub", "priv"):
            plan = github.export_plan(self.root, "free-src", dest)
            self.assertTrue(plan["ok"], plan)
            self.assertEqual(self.froms(plan), [], dest)
            why = {e["path"]: e["reason"] for e in plan["excluded"]}
            self.assertIn("declared source carries personal data (email", why["My Indicator.pine"], dest)
            self.assertTrue(any(w.startswith("source My Indicator.pine excluded") for w in plan["warnings"]))

    def test_commercial_product_keeps_its_recorded_contact_but_not_another_address(self):
        pdir = helpers.make_product_v3(self.root, slug="paid-c", profile="COMMERCIAL")
        self.write(pdir, licensing.FIELDS_REL, json.dumps({"PROVIDER_CONTACT": CONTACT}))
        self.write(pdir, "release/README.md", "# Paid C\nLicences: %s\n" % CONTACT)
        self.write(pdir, "release/RELEASE_NOTES.md", "# Notes\nAsk %s\n" % EMAIL)
        for dest in ("pub", "priv"):
            plan = github.export_plan(self.root, "paid-c", dest)
            self.assertTrue(plan["ok"], plan)
            self.assertIn("release/README.md", self.froms(plan), dest)
            self.assertNotIn("release/RELEASE_NOTES.md", self.froms(plan), dest)

    def test_recorded_contact_named_after_the_account_is_not_an_account_trace(self):
        pdir = helpers.make_product_v3(self.root, slug="paid-acct", profile="COMMERCIAL")
        contact = "fictacct" + AT + "fict-vendor-nowhere.net"
        self.write(pdir, licensing.FIELDS_REL, json.dumps({"PROVIDER_CONTACT": contact}))
        self.write(pdir, "release/README.md", "# Paid\nLicences: %s\n" % contact)
        self.write(pdir, "release/RELEASE_NOTES.md", "# Notes\nfrom fictacct" + AT + "workstation.local\n")
        with mock.patch.object(distribution, "system_account", return_value="fictacct"):
            plan = github.export_plan(self.root, "paid-acct", "pub")
        self.assertEqual(self.froms(plan), ["release/README.md"])
        why = {e["path"]: e["reason"] for e in plan["excluded"]}
        self.assertIn("account-trace at line 2", why["release/RELEASE_NOTES.md"])

    def test_holder_identity_in_a_product_is_not_personal_data(self):
        pdir = helpers.make_product_v3(self.root, slug="free-id", profile="FREE")
        self.write(pdir, "README.md", "# Free\n© 2026 Holder Test — HolderAlias\n")
        plan = github.export_plan(self.root, "free-id", "pub")
        self.assertEqual(self.froms(plan), ["My Indicator.pine", "README.md"])

    def test_revalidation_refuses_a_document_that_gained_personal_data(self):
        pdir = helpers.make_product_v3(self.root, slug="free-late", profile="FREE")
        self.write(pdir, "README.md", "# Free\nclean\n")
        self.assertTrue(github.export_plan(self.root, "free-late", "pub")["ok"])
        self.write(pdir, "README.md", "# Free\nnow %s\n" % TEMP_VAR)
        ctx, refusal = github._revalidate(self.root, "free-late", "pub")
        self.assertIsNone(ctx)
        self.assertIn("the product changed since the plan", refusal["error"])


class TestExportImportedLegalDocumentPersonalData(_IsolatedGit, _ExportBase):
    """A declared original legal document carrying a personal path refuses the plan (never an incomplete set);
    an author's e-mail address in it is an attribution kept verbatim."""

    def setUp(self):
        _ExportBase.setUp(self)
        self.isolate_git(self.tmp.name)

    def tearDown(self):
        self.restore_git()
        _ExportBase.tearDown(self)

    def imported(self, slug, files):
        pdir = helpers.make_product_v3(self.root, slug=slug, profile="FREE",
                                       header="// SPDX-License-Identifier: MIT\n//@version=6\n",
                                       license_overrides={"id": None, "grant": "license", "origin": "imported",
                                                          "status": "to-analyse"})
        for rel, text in files.items():
            self.write(pdir, rel, text)
        self.assertTrue(licensing.confirm_publication(self.root, slug, license_id="MIT")["ok"])
        self.assertTrue(licensing.confirm_publication(self.root, slug, license_documents=sorted(files))["ok"])
        return pdir

    def test_legal_document_with_a_personal_path_refuses_the_plan(self):
        mit = "MIT License\n\nCopyright (c) 2024 Fict Author <%s>\n" % EMAIL
        self.imported("mit-ok", {"LICENSE": mit})
        plan = github.export_plan(self.root, "mit-ok", "pub")
        self.assertTrue(plan["ok"], plan)
        self.assertIn("LICENSE", self.froms(plan))
        self.imported("mit-bad", {"LICENSE": mit + "kept in %s\n" % HOME_PATH})
        for dest in ("pub", "priv"):
            plan = github.export_plan(self.root, "mit-bad", dest)
            self.assertFalse(plan["ok"], plan)
            self.assertIn("carries personal data (personal-path at line 4)", plan["error"])
            self.assertIn("never an incomplete set", plan["error"])


class TestPrivateProfileWithPublicSource(_ExportBase):
    """PRV-4: profile and source visibility disagree."""

    def make(self, slug="priv-pub-d", profile="PRIVATE"):
        return helpers.make_product_v3(self.root, slug=slug, profile=profile,
                                       license_overrides={"source_visibility": "public"})

    def test_scan_signals_the_divergence(self):
        self.make()
        self.make("paid-pub", "COMMERCIAL")
        for slug in ("priv-pub-d", "paid-pub"):
            p = next(x for x in scan.scan_workspace(self.root)["products"] if x["slug"] == slug)
            found = [f for f in p["findings"] if f["code"] == "PROFILE_AXES_DIVERGENCE"]
            self.assertEqual(len(found), 1, slug)
            self.assertIn("source_visibility 'public'", found[0]["detail"])
            self.assertEqual(found[0]["severity"], "WARNING")

    def test_public_destination_needs_an_explicit_confirmation(self):
        self.make()
        plan = github.export_plan(self.root, "priv-pub-d", "pub")
        self.assertFalse(plan["ok"], plan)
        self.assertIn("confirmation required", plan["error"])
        self.assertEqual(plan["public_source_confirmation"]["confirmed"], False)
        self.assertIsNone(plan["staging"])
        plan = github.export_plan(self.root, "priv-pub-d", "pub", confirm_public_source=True)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(self.froms(plan), ["My Indicator.pine"])
        self.assertTrue(plan["public_source_confirmation"]["confirmed"])
        self.assertTrue(any("confirmed by the holder" in w for w in plan["warnings"]))
        ctx, refusal = github._revalidate(self.root, "priv-pub-d", "pub")
        self.assertIsNone(refusal)
        # a private destination, or a FREE public product, needs no confirmation
        self.assertTrue(github.export_plan(self.root, "priv-pub-d", "priv")["ok"])
        helpers.make_product_v3(self.root, slug="free-ok", profile="FREE")
        free = github.export_plan(self.root, "free-ok", "pub")
        self.assertTrue(free["ok"], free)
        self.assertNotIn("public_source_confirmation", free)

    def test_cli_flag(self):
        self.make()
        from tools.pws_workspace import __main__ as cli
        for extra, code in (([], 1), (["--confirm-public-source"], 0)):
            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli.main(["--root", str(self.root), "github", "export-plan", "--slug", "priv-pub-d",
                               "--destination", "pub"] + extra)
            self.assertEqual(rc, code, out.getvalue()[-400:])


class TestClosedCodeFingerprintWhitespace(_ExportBase):
    """PRV-8: the same code line with spaces removed or added is still the closed source."""

    CODE = ("ribbonFast = ta.ema(close, 21) * 2.5\n"
            "ribbonSlow = ta.sma(close, 55) - ribbonFast\n"
            "signalLine = ta.crossover(ribbonFast, ribbonSlow)\n")

    def test_own_closed_source_without_spaces(self):
        pdir = helpers.make_product_v3(self.root, slug="closed-one", profile="PRIVATE",
                                       body=helpers.MINIMAL_BODY + self.CODE)
        self.write(pdir, "release/README.md", "# Closed\nInternals: ribbonFast=ta.ema(close,21)*2.5\n")
        plan = github.export_plan(self.root, "closed-one", "pub")
        self.assertNotIn("release/README.md", self.froms(plan))
        why = {e["path"]: e["reason"] for e in plan["excluded"]}
        self.assertIn("reproduces 1 code line(s) of the closed source", why["release/README.md"])

    def test_other_closed_source_with_extra_spaces(self):
        helpers.make_product_v3(self.root, slug="closed-two", profile="PRIVATE", body=helpers.MINIMAL_BODY + self.CODE)
        pdir = helpers.make_product_v3(self.root, slug="free-copy", profile="FREE")
        spaced = "\n".join("    " + line.replace("(", " ( ").replace(",", " , ") for line in self.CODE.splitlines())
        self.write(pdir, "release/README.md", "# Notes\n%s\n" % spaced.replace(" = ", "="))
        plan = github.export_plan(self.root, "free-copy", "pub")
        self.assertNotIn("release/README.md", self.froms(plan))


class TestBuildDistributionUncommitted(unittest.TestCase):
    """PRV-9: build-distribution and the uncommitted content of shipped files."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls.tmp.name) / "source repo"
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True).stdout
        for rel in (p.decode() for p in tracked.split(b"\0") if p):
            if rel.startswith(("docs/maintenance/", "scripts/")) or not (ROOT / rel).is_file():
                continue
            dst = cls.src / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(ROOT / rel), str(dst))
        env = dict(os.environ, GIT_AUTHOR_NAME="tests", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="tests", GIT_COMMITTER_EMAIL="t@example.invalid")
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture", "--no-verify"]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(cls.src)] + cmd, env=env,
                           capture_output=True, check=True)
        readme = cls.src / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8") + "\nUNCOMMITTED LINE\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_library_build_lists_and_warns(self):
        target = Path(self.tmp.name) / "lib build"
        r = distribution.build(self.src, target, account="agent")
        self.assertEqual(r["uncommitted_shipped"], ["README.md"])
        self.assertTrue(r["warnings"] and "differ from the last commit" in r["warnings"][0], r.get("warnings"))
        marker = json.loads((target / distribution.MARKER).read_text(encoding="utf-8"))
        self.assertEqual(marker["uncommitted_shipped"], ["README.md"])

    def test_refused_when_committed_content_is_required(self):
        target = Path(self.tmp.name) / "strict build"
        r = distribution.build(self.src, target, account="agent", require_committed=True)
        self.assertFalse(r["ok"])
        self.assertIn("README.md", r["error"])
        self.assertFalse(target.exists())

    def test_cli_refuses_without_allow_dirty(self):
        from tools.pws_workspace import __main__ as cli
        with mock.patch.object(distribution, "system_account", return_value="agent"):
            for extra, code, name in (([], 1, "cli strict"), (["--allow-dirty"], 0, "cli dirty")):
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = cli.main(["--root", str(self.src), "build-distribution", "--target",
                                   str(Path(self.tmp.name) / name)] + extra)
                self.assertEqual(rc, code, out.getvalue()[-600:])
                result = json.loads(out.getvalue())
                self.assertEqual(result["uncommitted_shipped"], ["README.md"])


class TestExportCommitIdentity(_IsolatedGit, unittest.TestCase):
    """PRV-11: the preview shows who the export commit will be attributed to."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.isolate_git(self.tmp.name)
        self.root = helpers.make_workspace(self.tmp.name)
        helpers.configure(self.root)
        self.bare = make_bare_with_main(self.tmp.name)
        self.assertTrue(github.destination_add(self.root, "local", "owner/local", "public", "", "main",
                                               url=str(self.bare))["ok"])
        helpers.make_product_v3(self.root, slug="free-one", profile="FREE")
        self.gh = FakeGitHub()
        self.gh.serve(self.bare, "owner/local")

    def tearDown(self):
        self.restore_git()
        self.tmp.cleanup()

    def test_identity_shown_with_a_noreply_suggestion(self):
        self.assertTrue(github.export_plan(self.root, "free-one", "local")["ok"])
        self.assertTrue(github.fetch(self.root, "local")["ok"])
        d = github.export_diff(self.root, "free-one", "local", **self.gh.kw)
        self.assertTrue(d["ok"], d)
        ident = d["commit_identity"]
        self.assertEqual(ident["author"], {"name": "tests", "email": "t@example.invalid"})
        self.assertEqual(ident["committer"]["email"], "t@example.invalid")
        self.assertFalse(ident["noreply"])
        self.assertIn("noreply", ident["suggestion"])
        self.assertTrue(any(w.startswith("commit identity <t@example.invalid> — ") for w in d["warnings"]))
        noreply = "12345+fictlogin" + AT + "users.noreply.github.com"
        os.environ.update({"GIT_AUTHOR_EMAIL": noreply, "GIT_COMMITTER_EMAIL": noreply})
        d = github.export_diff(self.root, "free-one", "local", **self.gh.kw)
        self.assertTrue(d["commit_identity"]["noreply"])
        self.assertNotIn("suggestion", d["commit_identity"])
        r = github.publish(self.root, "free-one", "local", "export", yes=True, **self.gh.kw)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["commit_identity"]["author"]["email"], noreply)
        log = subprocess.run(["git", "log", "-1", "--format=%ae", "main"], cwd=str(self.bare),
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(log, noreply)


if __name__ == "__main__":
    unittest.main()
