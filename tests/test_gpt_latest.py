#!/usr/bin/env python3
"""gpt-latest aliases: resolved from the Codex catalogue to one exact slug."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ringer  # noqa: E402
import ringer_gpt_latest as latest  # noqa: E402
from ringer_gpt_latest import ModelAliasError  # noqa: E402
from ringer_routing import ModelAssessmentError, ResolvedRoute, supported_efforts_for, validate_model_assessment  # noqa: E402

# Shape and ordering copied from `codex debug models` (Codex 0.174.0, 5 Dec 2026).
CATALOGUE = {
    "models": [
        {"slug": "gpt-6.2-sol", "visibility": "list", "priority": 1},
        {"slug": "gpt-6.2-astra", "visibility": "list", "priority": 2},
        {"slug": "gpt-6.1-terra", "visibility": "list", "priority": 3},
        {"slug": "gpt-reserve", "visibility": "hide", "priority": 4},
        {"slug": "gpt-6.1-sol", "visibility": "list", "priority": 5},
        {"slug": "gpt-6-astra", "visibility": "list", "priority": 6},
        {"slug": "gpt-6-sol", "visibility": "list", "priority": 7},
        {"slug": "gpt-6-luna", "visibility": "list", "priority": 8},
        {"slug": "gpt-5.6-sol", "visibility": "hide", "priority": 9},
        {"slug": "gpt-5.6-luna", "visibility": "list", "priority": 11},
        {"slug": "codex-auto-review", "visibility": "hide", "priority": 12},
    ]
}


class CatalogueTestCase(unittest.TestCase):
    def use_catalogue(self, catalogue: object = CATALOGUE) -> Path:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "models.json"
        path.write_text(json.dumps(catalogue), encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {latest.MODELS_FILE_ENV: str(path)})
        patcher.start()
        self.addCleanup(patcher.stop)
        latest.clear_cache()
        self.addCleanup(latest.clear_cache)
        return path


class ResolutionTests(CatalogueTestCase):
    def test_bare_alias_is_newest_listed_version_with_codex_priority_breaking_ties(self) -> None:
        self.use_catalogue()
        self.assertEqual(latest.resolve_model("gpt-latest"), "gpt-6.2-sol")

    def test_tier_alias_is_newest_version_of_that_tier(self) -> None:
        self.use_catalogue()
        self.assertEqual(latest.resolve_model("gpt-latest-astra"), "gpt-6.2-astra")
        self.assertEqual(latest.resolve_model("gpt-latest-sol"), "gpt-6.2-sol")
        self.assertEqual(latest.resolve_model("gpt-latest-terra"), "gpt-6.1-terra")
        self.assertEqual(latest.resolve_model("gpt-latest-luna"), "gpt-6-luna")

    def test_alias_follows_the_catalogue_when_a_newer_model_appears(self) -> None:
        newer = {"models": CATALOGUE["models"] + [{"slug": "gpt-6.10-astra", "visibility": "list", "priority": 20}]}
        self.use_catalogue(newer)
        self.assertEqual(latest.resolve_model("gpt-latest-astra"), "gpt-6.10-astra")

    def test_hidden_and_non_gpt_entries_are_never_chosen(self) -> None:
        only_hidden = {"models": [
            {"slug": "gpt-reserve", "visibility": "hide", "priority": 1},
            {"slug": "gpt-9-astra", "visibility": "hide", "priority": 2},
            {"slug": "codex-auto-review", "visibility": "list", "priority": 3},
        ]}
        self.use_catalogue(only_hidden)
        with self.assertRaises(ModelAliasError):
            latest.resolve_model("gpt-latest")

    def test_missing_tier_fails_closed_without_falling_back(self) -> None:
        self.use_catalogue()
        with self.assertRaises(ModelAliasError):
            latest.resolve_model("gpt-latest-nova")
        self.assertEqual(latest.resolve_model("gpt-latest-nova", required=False), "gpt-latest-nova")

    def test_exact_slugs_and_other_engines_models_pass_through(self) -> None:
        self.use_catalogue()
        for model in ("gpt-6-astra", "gpt-5.6-sol", "openrouter/z-ai/glm-5.2", "gemini-4-carbon", ""):
            self.assertEqual(latest.resolve_model(model), model)
        self.assertFalse(latest.is_alias("gpt-latestish"))

    def test_unreadable_catalogue_fails_closed(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = mock.patch.dict(os.environ, {latest.MODELS_FILE_ENV: str(Path(temp.name) / "missing.json")})
        patcher.start()
        self.addCleanup(patcher.stop)
        latest.clear_cache()
        self.addCleanup(latest.clear_cache)
        with self.assertRaises(ModelAliasError):
            latest.resolve_model("gpt-latest-astra")

    def test_without_override_falls_back_to_codex_cache_file(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        (Path(temp.name) / "models_cache.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
        env = {"CODEX_HOME": temp.name, "PATH": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(latest.MODELS_FILE_ENV, None)
        os.environ.pop(latest.CODEX_BIN_ENV, None)
        latest.clear_cache()
        self.addCleanup(latest.clear_cache)
        self.assertEqual(latest.resolve_model("gpt-latest-astra"), "gpt-6.2-astra")


class RingerIntegrationTests(CatalogueTestCase):
    def engine(self, model_default: str = "") -> ringer.EngineConfig:
        return ringer.EngineConfig(
            name="codex",
            bin="/usr/local/bin/codex",
            args_template=("exec", "{model_args}", "{engine_args}", "{spec}"),
            full_access_args=(),
            sandbox_args=(),
            token_regex=None,
            model_default=model_default,
        )

    def test_worker_command_carries_the_exact_resolved_slug_and_explicit_effort(self) -> None:
        self.use_catalogue()
        command = ringer.build_worker_command(
            self.engine(), taskdir=Path("/tmp/x"), spec="do it", full_access=False,
            model="gpt-latest-astra", reasoning_effort="high",
        )
        self.assertEqual(command[command.index("-m") + 1], "gpt-6.2-astra")
        self.assertIn("model_reasoning_effort=high", command)
        self.assertNotIn("gpt-latest-astra", command)

    def test_engine_model_default_alias_resolves_in_the_command(self) -> None:
        self.use_catalogue()
        command = ringer.build_worker_command(
            self.engine("gpt-latest-sol"), taskdir=Path("/tmp/x"), spec="do it", full_access=False,
        )
        self.assertEqual(command[command.index("-m") + 1], "gpt-6.2-sol")

    def test_no_model_still_omits_the_flag(self) -> None:
        self.use_catalogue()
        command = ringer.build_worker_command(
            self.engine(), taskdir=Path("/tmp/x"), spec="do it", full_access=False,
        )
        self.assertNotIn("-m", command)

    def test_unresolvable_alias_never_reaches_a_worker(self) -> None:
        self.use_catalogue({"models": []})
        with self.assertRaises(ModelAliasError):
            ringer.build_worker_command(
                self.engine(), taskdir=Path("/tmp/x"), spec="do it", full_access=False,
                model="gpt-latest-astra",
            )

    def test_task_spec_and_config_resolve_the_alias_at_load(self) -> None:
        self.use_catalogue()
        spec = "Create the requested artifact in the current working directory, keep the change scoped."
        task = ringer.TaskSpec.from_obj({
            "key": "t", "spec": spec, "check": "true", "engine": "codex", "model": "gpt-latest-astra",
        })
        self.assertEqual(task.model, "gpt-6.2-astra")
        engines = ringer.load_engines({"codex": {"model_default": "gpt-latest-luna"}})
        self.assertEqual(engines["codex"].model_default, "gpt-6-luna")

    def test_assessment_may_record_the_alias_and_is_checked_against_the_exact_route(self) -> None:
        self.use_catalogue()
        row = {name: "x" for name in (
            "rationale", "alternative_considered", "context_plan", "verification",
            "escalation", "evidence", "uncertainty")}
        row.update(binding="sha256:b", engine="codex", model="gpt-latest-astra", effort="max",
                   billing_route="subscription", service_tier="standard")
        raw = {"schema": "ringer-model-assessment/v1", "coordinator": "c", "strategy": "s", "tasks": {"t": row}}
        route = ResolvedRoute("t", "sha256:b", "codex", "gpt-6.2-astra", "max", "subscription", "standard")
        validated = validate_model_assessment(raw, [route], resolve_model=latest.resolve_model)
        self.assertEqual(validated["t"]["model"], "gpt-6.2-astra")
        stale = ResolvedRoute("t", "sha256:b", "codex", "gpt-6-astra", "max", "subscription", "standard")
        with self.assertRaises(ModelAssessmentError):
            validate_model_assessment(raw, [stale], resolve_model=latest.resolve_model)
        row["model"] = "gpt-latest-nova"
        with self.assertRaises(ModelAssessmentError):
            validate_model_assessment(raw, [route], resolve_model=latest.resolve_model)

    def test_astra_effort_rules_apply_to_every_astra_release(self) -> None:
        for slug in ("gpt-6-astra", "gpt-6.2-astra", "gpt-7-astra"):
            self.assertEqual(supported_efforts_for(slug), {"low", "medium", "high", "xhigh", "max"})
        self.assertIsNone(supported_efforts_for("gpt-6.2-sol"))


if __name__ == "__main__":
    unittest.main()
