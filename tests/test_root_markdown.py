#!/usr/bin/env python3
"""Root Markdown files stay on a short allowlist of project documents."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_ROOT_MARKDOWN = frozenset({
    "AGENTS.md",
    "CONTRIBUTING.md",
    "LICENSE.md",
    "README.md",
})


class RootMarkdownTests(unittest.TestCase):
    def test_root_markdown_files_are_allowlisted(self) -> None:
        found = {path.name for path in ROOT.glob("*.md")}
        extra = sorted(found - ALLOWED_ROOT_MARKDOWN)
        missing = sorted(ALLOWED_ROOT_MARKDOWN - found)
        self.assertEqual([], extra, f"unexpected root Markdown files: {extra}")
        self.assertEqual([], missing, f"allowlisted root Markdown files missing: {missing}")

    def test_orig_files_are_ignored(self) -> None:
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("*.orig", gitignore)
