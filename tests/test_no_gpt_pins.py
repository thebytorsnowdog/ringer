"""Fail on pinned GPT releases outside the places that need exact slugs.

Ringer names GPT models by tier (gpt-latest-terra, gpt-latest-sol,
gpt-latest-astra); ringer_gpt_latest.py resolves the newest listed release.
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PIN_RE = re.compile(
    r"\bgpt-\d+(?:\.\d+)*(?:-[a-z]+)?\b|\b[56]\.\d+-(?:terra|sol|astra|luna)\b"
)

# Files that legitimately hold exact slugs: the resolver, rates, the registry,
# benchmark selectors and dated notes.
ALLOWED_PATHS = (
    "tests/",
    "registry/",
    "hud/vendor/",
    "ringer_gpt_latest.py",
    "ringer_costs.py",
    "scripts/ringer_benchmark.py",
    "docs/MODEL-NOTES.md",
    "docs/MODEL-COMPARISON.md",
    "docs/SUBSCRIPTION-COSTS.md",
    "docs/STEERING.md",
    "docs/history/ringer-live-artifacts-plan.md",
)

# Lines that explain pinning, or describe history, may name a release.
ALLOWED_LINE = re.compile(r"exact slug|matches gpt-|historical|retired|legacy", re.I)


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def pinned_lines(path: str, text: str) -> list[str]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if ALLOWED_LINE.search(line):
            continue
        for m in PIN_RE.finditer(line):
            hits.append(f"{path}:{n}: {m.group(0)}")
    return hits


class NoGptPins(unittest.TestCase):
    def test_pattern_catches_release_pins_only(self) -> None:
        self.assertEqual(len(pinned_lines("x", 'model = "gpt-6.2-astra"')), 1)
        self.assertEqual(len(pinned_lines("x", "luna/terra/sol & 6.2-astra")), 1)
        self.assertEqual(len(pinned_lines("x", "model_default = \"gpt-5.6-terra\"")), 1)
        self.assertEqual(pinned_lines("x", 'model_default = "gpt-latest-sol"'), [])
        self.assertEqual(pinned_lines("x", "historical: gpt-5.6-terra"), [])

    def test_repo_has_no_pinned_gpt_releases(self) -> None:
        try:
            files = tracked_files()
        except (OSError, subprocess.CalledProcessError) as exc:
            self.skipTest(f"git ls-files unavailable: {exc}")
        hits = []
        for path in files:
            if path.startswith(ALLOWED_PATHS) or ".bak" in path:
                continue
            try:
                text = (ROOT / path).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            hits.extend(pinned_lines(path, text))
        self.assertEqual(
            hits,
            [],
            "Name a tier (gpt-latest-terra, gpt-latest-sol, gpt-latest-astra), "
            "not a release:\n" + "\n".join(hits),
        )


if __name__ == "__main__":
    unittest.main()
