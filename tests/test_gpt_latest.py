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


class TierByTaskClassTests(CatalogueTestCase):
    SPEC = "Create the requested artifact in the current working directory, keep the change scoped."

    def task(self, **extra: object) -> ringer.TaskSpec:
        obj = {"key": "t", "spec": self.SPEC, "check": "true", "engine": "codex"}
        obj.update(extra)
        return ringer.TaskSpec.from_obj(obj)

    def test_every_existing_task_class_maps_to_a_tier_and_nothing_else_does(self) -> None:
        from ringer_delegation import CODEX_TIER_ALIAS_FOR_CLASS, codex_tier_alias, load_matrix

        classes = {row["id"] for row in load_matrix()["classes"]}
        self.assertEqual(set(CODEX_TIER_ALIAS_FOR_CLASS), classes)
        self.assertEqual(codex_tier_alias("bounded-detail"), "gpt-latest-terra")
        self.assertEqual(codex_tier_alias("consequential"), "gpt-latest-sol")
        self.assertEqual(codex_tier_alias("coordination"), "gpt-latest-astra")
        self.assertEqual(codex_tier_alias(""), "")
        self.assertEqual(codex_tier_alias("unknown"), "")

    def test_codex_task_without_a_model_gets_the_tier_for_its_class(self) -> None:
        self.use_catalogue()
        self.assertEqual(self.task(task_class="bounded-detail").model, "gpt-6.1-terra")
        self.assertEqual(self.task(task_class="consequential").model, "gpt-6.2-sol")
        self.assertEqual(self.task(task_class="coordination").model, "gpt-6.2-astra")

    def test_explicit_model_beats_the_tier(self) -> None:
        self.use_catalogue()
        self.assertEqual(self.task(task_class="coordination", model="gpt-6-sol").model, "gpt-6-sol")
        self.assertEqual(self.task(task_class="coordination", model="gpt-latest-luna").model, "gpt-6-luna")

    def test_task_without_a_class_keeps_the_engine_default_path(self) -> None:
        self.use_catalogue()
        self.assertEqual(self.task().model, "")

    def test_other_engines_and_auto_routing_are_unchanged(self) -> None:
        self.use_catalogue()
        self.assertEqual(self.task(engine="opencode", task_class="bounded-detail").model, "")
        self.assertEqual(self.task(engine="openrouter", task_class="bounded-detail").model, "")
        auto = ringer.TaskSpec.from_obj({"key": "t", "spec": self.SPEC, "check": "true", "task_class": "bounded-detail"})
        self.assertEqual((auto.engine, auto.model), ("auto", ""))

    def test_class_tier_beats_model_default_in_the_worker_command(self) -> None:
        self.use_catalogue()
        engine = ringer.EngineConfig(
            name="codex", bin="/usr/local/bin/codex",
            args_template=("exec", "{model_args}", "{engine_args}", "{spec}"),
            full_access_args=(), sandbox_args=(), token_regex=None,
            model_default=latest.resolve_model("gpt-latest-sol"),
        )
        for task_class, expected in (("bounded-detail", "gpt-6.1-terra"), ("coordination", "gpt-6.2-astra")):
            task = self.task(task_class=task_class)
            command = ringer.build_worker_command(
                engine, taskdir=Path("/tmp/x"), spec=task.spec, full_access=False,
                model=task.model, reasoning_effort="high",
            )
            self.assertEqual(command[command.index("-m") + 1], expected)
            self.assertIn("model_reasoning_effort=high", command)
        unclassified = self.task()
        command = ringer.build_worker_command(
            engine, taskdir=Path("/tmp/x"), spec=unclassified.spec, full_access=False, model=unclassified.model,
        )
        self.assertEqual(command[command.index("-m") + 1], "gpt-6.2-sol")

    def test_unresolvable_tier_stops_the_task_with_no_fallback(self) -> None:
        self.use_catalogue({"models": [{"slug": "gpt-6.2-sol", "visibility": "list", "priority": 1}]})
        task = self.task(task_class="coordination")
        self.assertEqual(task.model, "gpt-latest-astra")
        engine = ringer.EngineConfig(
            name="codex", bin="/usr/local/bin/codex",
            args_template=("exec", "{model_args}", "{spec}"),
            full_access_args=(), sandbox_args=(), token_regex=None,
        )
        with self.assertRaises(ModelAliasError):
            ringer.build_worker_command(
                engine, taskdir=Path("/tmp/x"), spec=task.spec, full_access=False, model=task.model,
            )

    def test_table_accepts_the_tiered_codex_route_on_the_subscription(self) -> None:
        from ringer_delegation import route_from_table

        for task_class, model in (("bounded-detail", "gpt-6.1-terra"), ("consequential", "gpt-6.2-sol"),
                                  ("coordination", "gpt-6.2-astra")):
            route = route_from_table(
                engine="codex", model=model, billing_route=None, task_class=task_class,
                allowance=None, configured_engines={"codex"}, policy=None,
            )
            self.assertEqual((route.engine, route.model), ("codex", model))
            self.assertIn(route.billing_route, (None, "subscription"))

    def test_tier_choice_does_not_change_effort_rules(self) -> None:
        self.assertEqual(supported_efforts_for("gpt-6.2-astra"), {"low", "medium", "high", "xhigh", "max"})
        self.assertIsNone(supported_efforts_for("gpt-6.2-sol"))
        self.assertIsNone(supported_efforts_for("gpt-6.1-terra"))


if __name__ == "__main__":
    unittest.main()


class LunaOutOfRouting(unittest.TestCase):
    """Terra is the floor tier; Luna runs only when a task names it."""

    def test_no_task_class_routes_to_luna_and_terra_is_the_floor(self) -> None:
        from ringer_delegation import CODEX_TIER_ALIAS_FOR_CLASS

        aliases = set(CODEX_TIER_ALIAS_FOR_CLASS.values())
        self.assertNotIn("gpt-latest-luna", aliases)
        self.assertIn("gpt-latest-terra", aliases)
        self.assertEqual(CODEX_TIER_ALIAS_FOR_CLASS["bounded-detail"], "gpt-latest-terra")

    def test_sample_config_default_is_not_luna(self) -> None:
        sample = (ROOT / "config.sample.toml").read_text(encoding="utf-8")
        for line in sample.splitlines():
            if line.strip().startswith("model_default"):
                self.assertNotIn("luna", line)


class AssessmentBindingTests(CatalogueTestCase):
    """The execution binding hashes the alias as written, not the slug it resolved to."""

    SPEC = {
        "key": "t",
        "spec": "Write a file.",
        "check": "true",
        "engine": "codex",
        "expect_files": ["a.txt"],
    }

    def binding(self, **task) -> str:
        return ringer.TaskSpec.from_obj({**self.SPEC, **task}).execution_binding

    def newer_catalogue(self) -> dict:
        extra = [
            {"slug": "gpt-6.3-astra", "visibility": "list", "priority": 0},
            {"slug": "gpt-6.2-terra", "visibility": "list", "priority": 0},
        ]
        return {"models": CATALOGUE["models"] + extra}

    def test_alias_binding_survives_a_new_release(self) -> None:
        self.use_catalogue()
        before = self.binding(model="gpt-latest-terra")
        self.assertEqual(ringer.TaskSpec.from_obj({**self.SPEC, "model": "gpt-latest-terra"}).model, "gpt-6.1-terra")
        self.use_catalogue(self.newer_catalogue())
        task = ringer.TaskSpec.from_obj({**self.SPEC, "model": "gpt-latest-terra"})
        self.assertEqual(task.model, "gpt-6.2-terra")
        self.assertEqual(task.execution_binding, before)

    def test_tier_picked_by_task_class_survives_a_new_release(self) -> None:
        self.use_catalogue()
        before = self.binding(task_class="coordination")
        self.use_catalogue(self.newer_catalogue())
        task = ringer.TaskSpec.from_obj({**self.SPEC, "task_class": "coordination"})
        self.assertEqual(task.model, "gpt-6.3-astra")
        self.assertEqual(task.execution_binding, before)

    def test_exact_slug_and_alias_bind_differently(self) -> None:
        self.use_catalogue()
        self.assertNotEqual(self.binding(model="gpt-6.1-terra"), self.binding(model="gpt-latest-terra"))
        self.assertNotEqual(self.binding(model="gpt-6.1-terra"), self.binding(model="gpt-6.2-sol"))

    def test_replacing_the_model_still_invalidates_the_binding(self) -> None:
        import dataclasses

        self.use_catalogue()
        task = ringer.TaskSpec.from_obj({**self.SPEC, "model": "gpt-latest-terra"})
        swapped = dataclasses.replace(task, model="gpt-6.2-sol")
        self.assertNotEqual(swapped.execution_binding, task.execution_binding)

    def test_template_manifest_assessment_binding_is_current(self) -> None:
        self.use_catalogue()
        raw = json.loads((ROOT / "templates/model-assessment/manifest.json").read_text(encoding="utf-8"))
        manifest = ringer.Manifest.from_obj(raw)
        recorded = raw["model_assessment"]["tasks"]["normalise-label"]["binding"]
        self.assertEqual(manifest.tasks[0].execution_binding, recorded)
