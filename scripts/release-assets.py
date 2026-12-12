"""Stage and verify the native Ringside release artefacts."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil


CONFIG = Path(__file__).resolve().parents[1] / "hud/tauri.conf.json"
CHECKSUMS = "SHA256SUMS"
MACOS_ARCHIVE = "Ringside.app.tar.gz"
# Keep the native bundle names separate from the existing release asset names.
BUNDLES = {
    "linux": {
        "Ringside_{version}_amd64.AppImage": "ringside_{version}_linux_amd64.AppImage",
        "Ringside_{version}_amd64.deb": "ringside_{version}_linux_amd64.deb",
        "Ringside-{version}-1.x86_64.rpm": "ringside_{version}_linux_x86_64.rpm",
    },
    "macos": {
        "Ringside_{version}_aarch64.dmg": "ringside_{version}_darwin_aarch64.dmg",
        MACOS_ARCHIVE: "ringside_{version}_darwin_aarch64.app.tar.gz",
    },
}


def asset_names(platform, version):
    return {
        bundle.format(version=version): name.format(version=version)
        for bundle, name in BUNDLES[platform].items()
    }


def checksums(assets):
    lines = []
    for asset in sorted(assets):
        if asset.is_symlink() or not asset.is_file() or asset.stat().st_size == 0:
            raise ValueError(f"expected a non-empty regular artefact: {asset}")
        with asset.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {asset.name}\n")
    return "".join(lines)


def stage(platform, version, destination, paths):
    bundles = {Path(path).absolute() for path in paths}
    if platform == "macos":
        # Tauri reports the app before generating its adjacent archive.
        bundles.update({bundle.with_name(MACOS_ARCHIVE) for bundle in bundles
                        if bundle.name == "Ringside.app"})

    selected = {}
    for native_name, name in asset_names(platform, version).items():
        native_names = {native_name, native_name.replace("Ringside", "ringside", 1)}
        matches = [bundle for bundle in bundles if bundle.name in native_names]
        if len(matches) != 1:
            raise ValueError(f"{platform}: expected one {native_name} bundle, found {len(matches)}")
        bundle = matches[0]
        if bundle.is_symlink() or not bundle.is_file() or bundle.stat().st_size == 0:
            raise ValueError(f"{platform}: expected a non-empty regular bundle: {bundle}")
        selected[name] = bundle

    destination.mkdir(parents=True)
    for name, bundle in selected.items():
        shutil.copyfile(bundle, destination / name)
    manifest = checksums(destination / name for name in selected)
    (destination / CHECKSUMS).write_text(manifest, encoding="ascii")


def verify(root, version):
    assets = []
    for platform in BUNDLES:
        folder = root / platform
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError(f"{platform}: missing platform artefacts in {folder}")
        names = set(asset_names(platform, version).values())
        expected = names | {CHECKSUMS}
        actual = {path.name for path in folder.iterdir()}
        if actual != expected:
            raise ValueError(f"{platform}: missing {sorted(expected - actual)}, "
                             f"unexpected {sorted(actual - expected)}")
        platform_assets = sorted(folder / name for name in names)
        manifest = folder / CHECKSUMS
        if (manifest.is_symlink() or not manifest.is_file()
                or manifest.read_bytes() != checksums(platform_assets).encode("ascii")):
            raise ValueError(f"{platform}: SHA-256 manifest does not match the artefacts")
        assets.extend(platform_assets)
    unexpected = {path.name for path in root.iterdir()} - BUNDLES.keys()
    if unexpected:
        raise ValueError(f"unexpected entries in {root}: {sorted(unexpected)}")
    return assets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    staging = commands.add_parser("stage")
    staging.add_argument("platform", choices=BUNDLES)
    staging.add_argument("directory", type=Path)
    verification = commands.add_parser("verify")
    verification.add_argument("directory", type=Path)
    args = parser.parse_args()

    try:
        version = json.loads(CONFIG.read_text(encoding="utf-8"))["version"]
        if args.command == "stage":
            paths = json.loads(os.environ["ARTIFACT_PATHS"])
            if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
                raise ValueError("ARTIFACT_PATHS must be a JSON list of paths")
            stage(args.platform, version, args.directory, paths)
        else:
            for asset in verify(args.directory, version):
                print(asset)
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"release artefacts: {error}\n")


if __name__ == "__main__":
    main()
