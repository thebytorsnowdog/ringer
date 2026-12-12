import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import patch

from ringer import source_files


ROOT = Path(__file__).resolve().parent
RELEASE_SCRIPT = ROOT / "scripts/release-assets.py"
RELEASE_WORKFLOW = ROOT / ".github/workflows/release.yml"
VERSION = json.loads((ROOT / "hud/tauri.conf.json").read_text(encoding="utf-8"))["version"]
LINUX_BUNDLES = (
    f"Ringside_{VERSION}_amd64.AppImage",
    f"Ringside_{VERSION}_amd64.deb",
    f"Ringside-{VERSION}-1.x86_64.rpm",
)
MACOS_DMG = f"Ringside_{VERSION}_aarch64.dmg"
MACOS_ARCHIVE = "Ringside.app.tar.gz"
RELEASE_ASSETS = {
    "linux": {
        f"ringside_{VERSION}_linux_amd64.AppImage",
        f"ringside_{VERSION}_linux_amd64.deb",
        f"ringside_{VERSION}_linux_x86_64.rpm",
    },
    "macos": {
        f"ringside_{VERSION}_darwin_aarch64.dmg",
        f"ringside_{VERSION}_darwin_aarch64.app.tar.gz",
    },
}


class SourceTraversalTests(unittest.TestCase):
    def test_prunes_excluded_trees_before_enumeration(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for directory in (".private", "target", "src/dist", "src"):
                folder = root / directory
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "notes.md").write_text("notes", encoding="utf-8")
            (root / "alias.md").symlink_to(root / "target/notes.md")

            scandir = os.scandir

            def scan(path):
                self.assertNotIn(Path(path).name, {".private", "target", "dist"})
                return scandir(path)

            with patch("os.scandir", side_effect=scan):
                files, _ = source_files([root], max_files=10)
            self.assertEqual([root / "src/notes.md"], files)

    def test_file_limit_preserves_path_order_and_stops_descent(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in ("a.md", "a/z.md", "a/b.md", "later/last.md"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("notes", encoding="utf-8")

            expected = sorted(root.rglob("*.md"))[:2]
            scandir = os.scandir

            def scan(path):
                self.assertNotEqual(Path(path), root / "later")
                return scandir(path)

            with patch("os.scandir", side_effect=scan):
                files, skipped = source_files([root], max_files=2)
            self.assertEqual(expected, files)
            self.assertIn("file limit reached: 2", skipped)


class ReleaseAssetsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.downloads = self.root / "ringside-release"

    def run_assets(self, *args, **env):
        return subprocess.run(
            [sys.executable, str(RELEASE_SCRIPT), *map(str, args)],
            cwd=ROOT,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
        )

    def stage(self, platform, filenames, *, unlisted=()):
        native = self.root / platform
        native.mkdir(exist_ok=True)
        for filename in (*filenames, *unlisted):
            path = native / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".app":
                path.mkdir(exist_ok=True)
            else:
                path.write_bytes(filename.encode())
        return self.run_assets(
            "stage", platform, self.downloads / platform,
            ARTIFACT_PATHS=json.dumps([str(native / name) for name in filenames]),
        )

    def stage_linux(self):
        result = self.stage("linux", LINUX_BUNDLES)
        self.assertEqual(0, result.returncode, result.stderr)

    def stage_macos(self):
        result = self.stage("macos", (MACOS_DMG, "macos/Ringside.app"),
                            unlisted=(f"macos/{MACOS_ARCHIVE}",))
        self.assertEqual(0, result.returncode, result.stderr)

    def test_tag_build_and_publication_are_separate(self):
        workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        build, separator, publish = workflow.partition("\n  publish:\n")
        self.assertTrue(separator, "tag workflow needs a separate publication job")
        self.assertNotIn("contents: write", build)
        self.assertNotIn("GITHUB_TOKEN", build)
        self.assertIn("needs: build", publish)
        self.assertEqual(1, publish.count("gh release create"))
        self.assertLess(
            publish.index("release-assets.py verify"), publish.index("gh release create")
        )

    def test_verifies_both_platforms_and_preserves_asset_names(self):
        self.stage_linux()
        self.stage_macos()
        result = self.run_assets("verify", self.downloads)
        self.assertEqual(0, result.returncode, result.stderr)
        expected = [self.downloads / platform / name
                    for platform, names in RELEASE_ASSETS.items() for name in sorted(names)]
        self.assertEqual(expected, [Path(path) for path in result.stdout.splitlines()])
        for platform, names in RELEASE_ASSETS.items():
            self.assertEqual(names | {"SHA256SUMS"},
                             {path.name for path in (self.downloads / platform).iterdir()})

    def test_explicit_archive_and_discovered_archive_stage_once(self):
        for app_paths in ((), ("macos/Ringside.app",)):
            with self.subTest(app_paths=app_paths):
                result = self.stage("macos", (MACOS_DMG, f"macos/{MACOS_ARCHIVE}", *app_paths))
                self.assertEqual(0, result.returncode, result.stderr)
                staged = self.downloads / "macos"
                self.assertEqual(RELEASE_ASSETS["macos"] | {"SHA256SUMS"},
                                 {path.name for path in staged.iterdir()})
                self.assertEqual(2, len((staged / "SHA256SUMS").read_text().splitlines()))
                staged.rename(self.root / f"staged-{len(app_paths)}")

    def test_lowercase_native_package_names_stage_with_release_names(self):
        appimage, deb, rpm = LINUX_BUNDLES
        result = self.stage("linux", (appimage, deb.lower(), rpm.lower()))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(RELEASE_ASSETS["linux"] | {"SHA256SUMS"},
                         {path.name for path in (self.downloads / "linux").iterdir()})

    def test_missing_native_bundle_blocks_staging(self):
        for platform, filenames, missing in (
            ("linux", LINUX_BUNDLES[:-1], LINUX_BUNDLES[-1]),
            ("macos", (MACOS_DMG, "macos/Ringside.app"), MACOS_ARCHIVE),
        ):
            with self.subTest(platform=platform):
                result = self.stage(platform, filenames)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(missing, result.stderr)
                self.assertFalse((self.downloads / platform).exists())

    def test_distinct_macos_archives_block_staging(self):
        result = self.stage("macos", (MACOS_DMG, "macos/Ringside.app", f"other/{MACOS_ARCHIVE}"),
                            unlisted=(f"macos/{MACOS_ARCHIVE}",))
        self.assertNotEqual(0, result.returncode)
        self.assertIn(MACOS_ARCHIVE, result.stderr)
        self.assertIn("found 2", result.stderr)

    def test_wrong_native_architecture_or_version_blocks_staging(self):
        for platform, filenames in (
            ("linux", (*LINUX_BUNDLES[:-1], f"Ringside-{VERSION}-1.aarch64.rpm")),
            ("linux", ("Ringside_999.0.0_amd64.AppImage", *LINUX_BUNDLES[1:])),
            ("macos", (f"Ringside_{VERSION}_x64.dmg", MACOS_ARCHIVE)),
            ("macos", ("Ringside_999.0.0_aarch64.dmg", MACOS_ARCHIVE)),
        ):
            with self.subTest(filenames=filenames):
                result = self.stage(platform, filenames)
                self.assertNotEqual(0, result.returncode)
                self.assertIn(platform, result.stderr)
                self.assertFalse((self.downloads / platform).exists())

    def test_missing_platform_blocks_release(self):
        self.stage_linux()
        result = self.run_assets("verify", self.downloads)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertIn("macos", result.stderr)

    def test_wrong_platform_digest_blocks_release(self):
        self.stage_linux()
        self.stage_macos()
        linux, macos = self.downloads / "linux", self.downloads / "macos"
        (macos / "SHA256SUMS").write_bytes((linux / "SHA256SUMS").read_bytes())
        result = self.run_assets("verify", self.downloads)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertIn("macos", result.stderr)

    def test_modified_bytes_block_release(self):
        self.stage_linux()
        self.stage_macos()
        for platform, pattern in (("linux", "*.deb"), ("macos", "*.app.tar.gz")):
            with self.subTest(platform=platform):
                asset = next((self.downloads / platform).glob(pattern))
                original = asset.read_bytes()
                asset.write_bytes(b"changed after staging")
                result = self.run_assets("verify", self.downloads)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual("", result.stdout)
                self.assertIn(platform, result.stderr)
                asset.write_bytes(original)

    def test_missing_or_wrong_version_staged_archive_blocks_release(self):
        self.stage_linux()
        self.stage_macos()
        archive = next((self.downloads / "macos").glob("*.app.tar.gz"))
        wrong_version = archive.with_name("ringside_999.0.0_darwin_aarch64.app.tar.gz")
        archive.rename(wrong_version)
        result = self.run_assets("verify", self.downloads)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertIn(archive.name, result.stderr)
        self.assertIn(wrong_version.name, result.stderr)

    def test_unexpected_staged_file_blocks_release(self):
        self.stage_linux()
        self.stage_macos()
        (self.downloads / "extra.dmg").write_bytes(b"extra")
        result = self.run_assets("verify", self.downloads)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertIn("extra.dmg", result.stderr)

    def test_publish_step_requires_both_platforms_and_creates_one_draft(self):
        workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")
        _, marker, step = workflow.partition("      - name: Verify installers and create draft release\n")
        self.assertTrue(marker, "expected a dedicated publication step")
        script = dedent(step.split("        run: |\n", 1)[1])
        calls = self.root / "calls"
        gh = self.root / "gh"
        gh.write_text(
            '#!/bin/bash\nprintf "%s\\n" "$@" >> "$CALLS"\n'
            'if [ "$1" = api ]; then printf "%s\\n" "$EXISTING_TAG"; fi\n',
            encoding="utf-8",
        )
        gh.chmod(0o755)

        def publish(existing_tag=""):
            return subprocess.run(
                ["bash", "-eo", "pipefail", "-c", script], cwd=ROOT,
                env={**os.environ, "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                     "RUNNER_TEMP": str(self.root), "CALLS": str(calls),
                     "GITHUB_REF_NAME": "vfixture", "GH_REPO": "fixture/ringer",
                     "EXISTING_TAG": existing_tag},
                capture_output=True, text=True,
            )

        self.stage_linux()
        result = publish()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("macos", result.stderr)
        self.assertFalse(calls.exists())

        self.stage_macos()
        result = publish()
        self.assertEqual(0, result.returncode, result.stderr)
        args = calls.read_text(encoding="utf-8").splitlines()
        release_args = args[args.index("release"):]
        self.assertEqual(["release", "create", "vfixture", "--verify-tag", "--draft",
                          "--title", "ringside vfixture"], release_args[:7])
        self.assertEqual(5, len(release_args[7:]))
        self.assertEqual({self.downloads / platform / name
                          for platform, names in RELEASE_ASSETS.items() for name in names},
                         {Path(arg) for arg in release_args[7:]})
        self.assertTrue(all(Path(arg).is_file() for arg in release_args[7:]))

        result = publish(existing_tag="vfixture")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("already exists", result.stderr)
        self.assertEqual(1, calls.read_text(encoding="utf-8").splitlines().count("create"))


if __name__ == "__main__":
    unittest.main()
