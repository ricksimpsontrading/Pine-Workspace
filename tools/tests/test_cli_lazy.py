# SPDX-License-Identifier: Apache-2.0
"""The CLI runs a submodule only when a command uses it (importlib.util.LazyLoader in __main__)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PROBE = r'''
import contextlib, io, json, sys
from tools.pws_workspace import __main__ as cli
with contextlib.redirect_stdout(io.StringIO()) as out:
    code = cli.main(["version"])
names = ("update", "guard", "doctor", "session", "menu", "migration", "standard", "tooling", "tv_mode", "banner")
before = {n: type(sys.modules["tools.pws_workspace." + n]).__name__ for n in names}
pattern = cli.guard.DECL_RE.pattern          # first attribute access runs the module
after = type(sys.modules["tools.pws_workspace.guard"]).__name__
print(json.dumps({"code": code, "version": json.loads(out.getvalue()), "before": before, "after": after, "pattern": pattern,
                  "same": cli.guard is sys.modules["tools.pws_workspace.guard"]}))
'''


class LazyCliModules(unittest.TestCase):
    def test_command_loads_only_what_it_uses(self):
        p = subprocess.run([sys.executable, "-c", PROBE], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(r["code"], 0)
        self.assertIn("workspace_version", r["version"])
        self.assertEqual(set(r["before"].values()), {"_LazyModule"}, r["before"])   # not run by `version`
        self.assertEqual(r["after"], "module")                                       # run on first use
        self.assertTrue(r["pattern"].startswith("^"))
        self.assertTrue(r["same"])


if __name__ == "__main__":
    unittest.main()
