# SPDX-License-Identifier: Apache-2.0
"""LICENSING.md states that the core sources (tooling and tests) carry their SPDX identifier."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CoreSpdx(unittest.TestCase):
    def test_every_python_file_of_the_core_carries_an_spdx_identifier(self):
        missing = [str(p.relative_to(ROOT)) for p in sorted((ROOT / "tools").rglob("*.py"))
                   if "node_modules" not in p.parts and "SPDX-License-Identifier:" not in p.read_text(encoding="utf-8")[:300]]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
