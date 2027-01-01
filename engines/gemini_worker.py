#!/usr/bin/env python3
"""Subscription Gemini worker adapter for Ringer (uses Antigravity CLI `agy` with Google AI Ultra subscription OAuth)."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

DEFAULT_AGY_BIN = os.path.expanduser("~/.local/share/mise/installs/antigravity-cli/latest/agy")

EFFORT_LEVEL_MAP: dict[str, str] = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "high",
    "max": "high",
}

EXTENDED_EFFORT_LEVEL_MAP: dict[str, str] = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "xhigh",
}

AGY_EFFORT_FLAG_MAP: dict[str, str] = {
    "minimal": "low",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}

EXPLICIT_AGY_MODELS = {
    "gemini-4-carbon-low",
    "gemini-4-carbon-medium",
    "gemini-4-carbon-high",
    "gemini-4-neon-low",
    "gemini-4-neon-medium",
    "gemini-4-neon-high",
    "gemini-4-neon-xhigh",
    "gemini-helium-low",
    "gemini-helium-medium",
    "gemini-helium-high",
    "gemini-helium-xhigh",
    "gemini-4-hydrogen-low",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-xhigh",
    "gemini-4-argon-low",
    "gemini-4-argon-medium",
    "gemini-4-argon-high",
}


def normalize_model(model: str, effort: str) -> str:
    clean = model.strip().lower()
    effort_clean = effort.strip().lower()
    tier = EFFORT_LEVEL_MAP.get(effort_clean, "medium")
    extended_tier = EXTENDED_EFFORT_LEVEL_MAP.get(effort_clean, "medium")
    if clean in EXPLICIT_AGY_MODELS:
        return clean
    if clean in {
        "",
        "pro",
        "auto",
        "neon",
        "gemini-4-neon",
        "gemini-pro",
        "gemini-2.5-pro",
        "gemini-3.1-pro-preview",
    }:
        return f"gemini-4-neon-{extended_tier}"
    if clean in {"gemini-3.8-flash-low", "gemini-3.8-flash-medium", "gemini-3.8-flash-high"}:
        suffix = clean.removeprefix("gemini-3.8-flash-")
        return f"gemini-helium-{suffix}"
    if clean in {
        "helium",
        "gemini-helium",
        "flash",
        "flash-lite",
        "gemini-flash",
        "gemini-2.5-flash",
        "gemini-3.8-flash",
        "gemini-3.8-flash-thinking",
    }:
        return f"gemini-helium-{extended_tier}"
    if clean in {"hydrogen", "gemini-4-hydrogen"}:
        return f"gemini-4-hydrogen-{extended_tier}"
    if clean in {"carbon", "gemini-4-carbon"}:
        return f"gemini-4-carbon-{tier}"
    if clean in {"argon", "gemini-4-argon", "gemini-4-argon-thinking"}:
        return f"gemini-4-argon-{tier}"
    return model.strip()


def parse_args(argv: list[str]) -> tuple[str, str, str, str, list[str]]:
    cwd = ""
    model = "gemini-4-neon"
    effort = "medium"
    spec = ""
    extra: list[str] = []
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--cwd" and idx + 1 < len(argv):
            cwd = argv[idx + 1]
            idx += 2
        elif arg.startswith("--cwd="):
            cwd = arg.partition("=")[2]
            idx += 1
        elif arg in {"-m", "--model"} and idx + 1 < len(argv):
            model = argv[idx + 1]
            idx += 2
        elif arg.startswith("--model="):
            model = arg.partition("=")[2]
            idx += 1
        elif arg in {"--effort", "--variant", "--reasoning-effort"} and idx + 1 < len(argv):
            effort = argv[idx + 1]
            idx += 2
        elif arg.startswith(("--effort=", "--variant=", "--reasoning-effort=")):
            effort = arg.partition("=")[2]
            idx += 1
        elif arg in {"-p", "--prompt"} and idx + 1 < len(argv):
            spec = argv[idx + 1]
            idx += 2
        elif arg.startswith("--prompt="):
            spec = arg.partition("=")[2]
            idx += 1
        else:
            extra.append(arg)
            idx += 1
    if not spec and extra:
        spec = extra.pop()
    return cwd, model, effort, spec, extra


SKIP_PERMISSIONS_FLAG = "--skip-permissions"
AGY_BYPASS_FLAG = "--dangerously-skip-permissions"
SYNTHETIC_T3_SSH_CONNECTION = "127.0.0.1 0 127.0.0.1 0"
STRIPPED_ENV_VARS: tuple[str, ...] = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "AGY_CLI_FORCE_FILE_TOKEN_STORAGE",
    "AGY_ACP_FORCE_FILE_STORAGE",
    "GEMINI_HOME",
)
STRIPPED_ENV_PREFIXES: tuple[str, ...] = ("ANTIGRAVITY_",)


def build_exec_args(argv: list[str]) -> tuple[list[str], dict[str, str], str]:
    cwd, model, effort, spec, extra = parse_args(argv)
    # agy auto-approves every tool, including shell commands, only on explicit
    # opt-in: Ringer passes --skip-permissions through full_access_args, or
    # through sandbox_args when an outer sandbox (e.g. bwrap) is the boundary.
    # agy's own --sandbox does not confine writes or network, so it is not one.
    skip_permissions = SKIP_PERMISSIONS_FLAG in extra
    extra = [arg for arg in extra if arg not in {SKIP_PERMISSIONS_FLAG, AGY_BYPASS_FLAG}]
    access = [AGY_BYPASS_FLAG] if skip_permissions else ["--mode", "accept-edits"]
    if not spec:
        raise ValueError("gemini_worker: missing prompt (-p <spec>)")
    target_cwd = cwd or os.getcwd()
    env = dict(os.environ)
    for var in STRIPPED_ENV_VARS:
        env.pop(var, None)
    for key in list(env):
        if key.startswith(STRIPPED_ENV_PREFIXES):
            env.pop(key, None)
    if env.get("SSH_CONNECTION") == SYNTHETIC_T3_SSH_CONNECTION:
        env.pop("SSH_CONNECTION", None)

    home_dir = Path(env.get("HOME") or (Path(target_cwd) / ".runtime" / "gemini"))
    (home_dir / ".gemini" / "antigravity-cli").mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(home_dir)

    agy_bin = env.get("RINGER_GEMINI_BIN") or DEFAULT_AGY_BIN
    if not Path(agy_bin).is_file():
        resolved = shutil.which("agy")
        if resolved:
            agy_bin = resolved
    normalized_model = normalize_model(model, effort)
    agy_effort = AGY_EFFORT_FLAG_MAP.get(effort.strip().lower(), "medium")
    cmd = [
        agy_bin,
        "-p",
        spec,
        "--model",
        normalized_model,
        "--effort",
        agy_effort,
        "--output-format",
        "stream-json",
        *access,
        "--disable-slash-commands",
        "--add-dir",
        target_cwd,
        *extra,
    ]
    return cmd, env, target_cwd


def main(argv: list[str]) -> int:
    try:
        cmd, env, target_cwd = build_exec_args(argv[1:])
    except Exception as exc:
        print(json.dumps({"type": "error", "error": {"type": "provider_error", "message": str(exc)}}))
        return 1
    os.chdir(target_cwd)
    os.execvpe(cmd[0], cmd, env)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
