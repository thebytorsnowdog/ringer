#!/usr/bin/env python3
"""Known helper copies stay on an allowlist of intentional duplicates."""
from __future__ import annotations

import ast
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# These helpers stay duplicated because the copies are not interchangeable.
KNOWN_DUPLICATES = {
    "atomic_write_json": frozenset({
        "ringer.py",
        "automation_discovery/manifest.py",
    }),
    "ringer_home": frozenset({
        "ringer.py",
        "hooks/ringer_nudge.py",
    }),
    "pid_is_alive": frozenset({
        "ringer.py",
        "hooks/ringer_nudge.py",
    }),
    "tail_lines": frozenset({
        "ringer.py",
        "hooks/ringer_nudge_antigravity.py",
    }),
}


def helper_definitions() -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for path in ROOT.rglob("*.py"):
        if any(part in {".git", "vendor", "__pycache__", "tests"} for part in path.parts):
            continue
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in KNOWN_DUPLICATES:
                found[node.name].add(str(path.relative_to(ROOT)))
    return found


class DuplicateHelperTests(unittest.TestCase):
    def test_known_helpers_match_the_allowlist(self) -> None:
        found = helper_definitions()
        for name, allowed in KNOWN_DUPLICATES.items():
            self.assertEqual(
                allowed,
                frozenset(found.get(name, set())),
                f"{name} definitions drifted from the allowlist",
            )
