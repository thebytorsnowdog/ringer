"""Resolve the symbolic Codex model aliases ``gpt-latest`` and ``gpt-latest-<tier>``.

Model slugs change with every release (gpt-6-astra, gpt-6.1-sol, gpt-6.2-astra).
The aliases let a manifest, a ``model_default`` or an ``ask --model`` say "the newest
GPT model" instead of naming one. The alias is resolved to one exact slug before the
worker command is built, so billing, attribution and the scoreboard still see the
exact model that ran. Nothing here ever falls back to another model: an alias that
cannot be resolved raises, and the run stops.

Source of truth is Codex's own model catalogue, read in this order:

1. the file named by ``RINGER_CODEX_MODELS_FILE`` (offline use and tests);
2. ``codex debug models`` (binary from ``RINGER_CODEX_BIN`` or ``PATH``);
3. ``$CODEX_HOME/models_cache.json`` (default ``~/.codex/models_cache.json``).

Only models Codex lists as visible are candidates, so hidden entries such as
``gpt-reserve`` are never chosen.

* ``gpt-latest``: the newest listed version; ties go to Codex's own priority order.
* ``gpt-latest-<tier>`` (for example ``gpt-latest-astra``): the newest listed version
  of that tier.

Reasoning effort is not part of the model slug and is untouched by the alias.
"""
from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALIAS_PREFIX = "gpt-latest"
ALIAS_RE = re.compile(r"^gpt-latest(?:-(?P<tier>[a-z][a-z0-9]*))?$")
SLUG_RE = re.compile(r"^gpt-(?P<version>\d+(?:\.\d+)*)(?:-(?P<tier>[a-z][a-z0-9]*))?$")
CATALOGUE_TIMEOUT_S = 20

MODELS_FILE_ENV = "RINGER_CODEX_MODELS_FILE"
CODEX_BIN_ENV = "RINGER_CODEX_BIN"


class ModelAliasError(ValueError):
    """The alias could not be resolved to one exact, listed model."""


@dataclass(frozen=True)
class CatalogueModel:
    slug: str
    version: tuple[int, ...]
    tier: str
    priority: int


def is_alias(model: str | None) -> bool:
    return isinstance(model, str) and ALIAS_RE.match(model.strip()) is not None


def parse_catalogue(raw: Any) -> list[CatalogueModel]:
    """Return visible GPT models from a Codex catalogue document."""
    rows = raw.get("models") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ModelAliasError("Codex model catalogue has no models list")
    models: list[CatalogueModel] = []
    for position, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("visibility") != "list":
            continue
        slug = row.get("slug")
        match = SLUG_RE.match(slug) if isinstance(slug, str) else None
        if match is None:
            continue
        priority = row.get("priority")
        models.append(
            CatalogueModel(
                slug=slug,
                version=tuple(int(part) for part in match.group("version").split(".")),
                tier=match.group("tier") or "",
                priority=priority if isinstance(priority, int) and not isinstance(priority, bool) else position,
            )
        )
    return models


def resolve_from_catalogue(alias: str, models: list[CatalogueModel]) -> str:
    match = ALIAS_RE.match(alias.strip())
    if match is None:
        raise ModelAliasError(f"{alias!r} is not a gpt-latest alias")
    tier = match.group("tier")
    candidates = [m for m in models if tier is None or m.tier == tier]
    if not candidates:
        what = f"tier {tier!r}" if tier else "any GPT model"
        raise ModelAliasError(
            f"{alias} cannot be resolved: the Codex model catalogue lists no visible model for {what}. "
            "Name an exact model instead."
        )
    # Newest version first, then Codex's own priority. Versions are zero-padded so
    # 6.2 outranks 6 and 6.0 ties with 6.
    width = max(len(m.version) for m in candidates)

    def newest_first(m: CatalogueModel) -> tuple[tuple[int, ...], int]:
        padded = m.version + (0,) * (width - len(m.version))
        return tuple(-part for part in padded), m.priority

    best = min(candidates, key=newest_first)
    return best.slug


def _read_models_file(path: Path) -> Any:
    try:
        return json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelAliasError(f"cannot read Codex model catalogue {path}: {exc}") from exc


def _codex_debug_models() -> Any | None:
    binary = os.environ.get(CODEX_BIN_ENV) or shutil.which("codex")
    if not binary:
        return None
    try:
        proc = subprocess.run(
            [binary, "debug", "models"],
            capture_output=True,
            text=True,
            timeout=CATALOGUE_TIMEOUT_S,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def load_catalogue() -> list[CatalogueModel]:
    override = os.environ.get(MODELS_FILE_ENV)
    if override:
        return parse_catalogue(_read_models_file(Path(override)))
    raw = _codex_debug_models()
    if raw is None:
        home = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
        cache = home / "models_cache.json"
        if not cache.is_file():
            raise ModelAliasError(
                "gpt-latest cannot be resolved: `codex debug models` is unavailable and "
                f"{cache} does not exist. Install Codex or name an exact model."
            )
        raw = _read_models_file(cache)
    return parse_catalogue(raw)


@functools.lru_cache(maxsize=None)
def _catalogue_cached(env_key: tuple[str, str, str, str]) -> tuple[list[CatalogueModel], str]:
    """Load the catalogue once per environment; cache a failure as its message."""
    try:
        return load_catalogue(), ""
    except ModelAliasError as exc:
        return [], str(exc)


def resolve_model(model: str, *, required: bool = True) -> str:
    """Return ``model`` unchanged unless it is a gpt-latest alias, then the exact slug.

    With ``required=False`` an unresolvable alias is returned as written so that a
    config or manifest can still load; ``required=True`` (used when a worker command
    is built) raises, so an alias never reaches a worker.
    """
    text = model.strip() if isinstance(model, str) else model
    if not is_alias(text):
        return model
    env_key = (
        os.environ.get(MODELS_FILE_ENV, ""),
        os.environ.get(CODEX_BIN_ENV, ""),
        os.environ.get("CODEX_HOME", ""),
        shutil.which("codex") or "",
    )
    models, error = _catalogue_cached(env_key)
    if error:
        if required:
            raise ModelAliasError(error)
        return model
    try:
        return resolve_from_catalogue(text, models)
    except ModelAliasError:
        if required:
            raise
        return model


def clear_cache() -> None:
    _catalogue_cached.cache_clear()
