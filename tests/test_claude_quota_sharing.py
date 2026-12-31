"""One Claude usage reading is shared, refusals are ridden out, and a failed check is never called exhaustion.

Observed on 31 December 2026: the usage endpoint answered one call, refused the next with HTTP 429 and
`Retry-After: 0`, and answered again about two minutes later. Three parallel tasks were reported as
"Quota blocked" while the account had used 15% of its 5-hour window.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ringer
import ringer_billing as billing

TOKEN = "claude-fixture-token-do-not-store"


def reading(five_h=15.0, seven_d=49.0):
    now = datetime.now(timezone.utc)
    return billing.parse_claude_quota_status({
        "five_hour": {"utilization": five_h, "resets_at": (now + timedelta(hours=4)).isoformat()},
        "seven_day": {"utilization": seven_d, "resets_at": (now + timedelta(days=5)).isoformat()},
    })


def refused():
    return billing.ClaudeQuotaUnavailableError("Claude quota probe returned HTTP 429")


class SharingCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.task = self.root / "task"
        self.task.mkdir()
        self.policy = self.root / "cost-policy.json"
        self.write_policy()
        self.waits = []

        async def no_wait(seconds):
            self.waits.append(seconds)

        for patcher in (
            patch.object(billing, "_read_claude_access_token", return_value=TOKEN),
            patch.object(billing, "_claude_quota_wait", new=no_wait),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_policy(self, **extra):
        self.policy.write_text(json.dumps({
            "monthly_api_cap_gbp": "0", "run_api_cap_gbp": "0", "automatic_paid_fallback": False,
            "subscription_auth_modes": ["claude"],
            "fx": {"usd_to_gbp": "0.8", "dated": datetime.now(timezone.utc).strftime("%Y-%m-%d")}, **extra,
        }), encoding="utf-8")

    async def admit(self, key="t1", run_id="r1", usage_dir=None):
        admission, _ = await billing.admit(
            usage_dir=usage_dir,
            policy_path=self.policy, engine="claude", binary="claude", model="opus", route="subscription",
            allowance=None, command=["claude", "-m", "opus", "-p", "do work"], spec="do work",
            taskdir=self.task, state_dir=self.state, run_id=run_id, task_key=key, attempt=1)
        return admission

    def saved(self):
        return self.state / "claude-quota-reading.json"

    def age_saved(self, seconds):
        """Rewrite every timestamp named observed_at, wherever the saved shape puts it."""
        old = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()

        def walk(node):
            if isinstance(node, dict):
                return {k: old if k == "observed_at" else walk(v) for k, v in node.items()}
            return [walk(v) for v in node] if isinstance(node, list) else node

        self.saved().write_text(json.dumps(walk(json.loads(self.saved().read_text()))), encoding="utf-8")
        return old

    def observe(self, **kwargs):
        return patch.object(billing, "observe_claude_account", new=AsyncMock(**kwargs))


class SharedReadingTests(SharingCase):
    async def test_parallel_tasks_make_one_check(self):
        async def slow(**_):
            await asyncio.sleep(0.05)
            return reading()

        with self.observe(side_effect=slow) as probe:
            admissions = await asyncio.gather(*(self.admit(f"t{i}") for i in range(6)))
        self.assertEqual([True] * 6, [a.allowed for a in admissions], [a.evidence for a in admissions])
        self.assertEqual(1, probe.await_count)
        self.assertEqual(1, len({a.evidence["quota_observed_at"] for a in admissions}))

    def test_separate_runs_started_together_make_one_check(self):
        calls, results = [], []

        async def slow(**_):
            calls.append(1)
            await asyncio.sleep(0.2)
            return reading()

        with patch.object(billing, "observe_claude_account", new=slow):
            threads = [threading.Thread(target=lambda i=i: results.append(asyncio.run(self.admit(run_id=f"r{i}"))))
                       for i in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(20)
        self.assertEqual([True] * 3, [a.allowed for a in results])
        self.assertEqual(1, len(calls))

    async def test_reading_older_than_the_reuse_window_is_refreshed(self):
        with self.observe(return_value=reading()):
            await self.admit()
        old = self.age_saved(billing.CLAUDE_QUOTA_REUSE_SECONDS + 5)
        with self.observe(return_value=reading(20)) as probe:
            admission = await self.admit()
        self.assertTrue(admission.allowed)
        self.assertEqual(1, probe.await_count)
        self.assertNotEqual(old, admission.evidence["quota_observed_at"])

    async def test_exhausted_reading_is_never_reused(self):
        with self.observe(return_value=reading(100)):
            blocked = await self.admit()
        self.assertFalse(blocked.allowed)
        self.assertEqual("quota", blocked.evidence["billing_failure_class"])
        with self.observe(return_value=reading(1)) as probe:
            admission = await self.admit()
        self.assertTrue(admission.allowed)
        self.assertEqual(1, probe.await_count)

    async def test_another_login_does_not_inherit_a_reading(self):
        with self.observe(return_value=reading()):
            await self.admit()
        with (patch.object(billing, "_read_claude_access_token", return_value="another-account-token"),
              self.observe(return_value=reading(100)) as probe):
            admission = await self.admit()
        self.assertEqual(1, probe.await_count)
        self.assertFalse(admission.allowed)

    async def test_signed_out_reports_the_login_not_a_saved_reading(self):
        with self.observe(return_value=reading()):
            await self.admit()
        missing = billing.AccountEvidenceError("Claude Code OAuth login is missing or invalid")
        with patch.object(billing, "_read_claude_access_token", side_effect=missing):
            admission = await self.admit()
        self.assertFalse(admission.allowed)
        self.assertEqual("permission", admission.evidence["billing_failure_class"])
        self.assertIn("login is missing", admission.evidence["billing_reason"])

    async def test_saved_file_is_private_holds_no_token_and_damage_is_ignored(self):
        with self.observe(return_value=reading()):
            await self.admit()
        self.assertEqual(0o600, stat.S_IMODE(self.saved().stat().st_mode))
        self.assertNotIn(TOKEN, self.saved().read_text())
        for damage in ("", "{", "[]", "null", '{"observed_at": 5}'):
            self.saved().write_text(damage, encoding="utf-8")
            with self.observe(return_value=reading()) as probe:
                self.assertTrue((await self.admit()).allowed, damage)
            self.assertEqual(1, probe.await_count, damage)

    async def test_future_dated_reading_is_ignored(self):
        with self.observe(return_value=reading()):
            await self.admit()
        self.age_saved(-600)
        with self.observe(return_value=reading()) as probe:
            self.assertTrue((await self.admit()).allowed)
        self.assertEqual(1, probe.await_count)


class RefusedCheckTests(SharingCase):
    async def test_refusal_falls_back_to_a_reading_the_policy_still_accepts(self):
        with self.observe(return_value=reading()):
            await self.admit()
        old = self.age_saved(400)
        with self.observe(side_effect=refused()) as probe:
            admission = await self.admit()
        self.assertTrue(admission.allowed, admission.evidence)
        self.assertEqual(old, admission.evidence["quota_observed_at"], "evidence must show the reading's real age")
        self.assertEqual((1, []), (probe.await_count, self.waits))

    async def test_policy_age_limit_still_wins(self):
        with self.observe(return_value=reading()):
            await self.admit()
        self.age_saved(90)
        self.write_policy(snapshot_max_age_seconds=60)
        with self.observe(side_effect=refused()):
            admission = await self.admit()
        self.assertFalse(admission.allowed)

    async def test_refusal_without_a_reading_waits_then_succeeds(self):
        with self.observe(side_effect=[refused(), reading()]) as probe:
            admission = await self.admit()
        self.assertTrue(admission.allowed, admission.evidence)
        self.assertEqual(2, probe.await_count)
        self.assertEqual(list(billing.CLAUDE_QUOTA_RETRY_WAITS[:1]), self.waits)

    async def test_lasting_refusal_blocks_and_says_quota_is_unknown(self):
        with self.observe(side_effect=refused()) as probe:
            admission = await self.admit()
        self.assertFalse(admission.allowed)
        self.assertEqual(1 + len(billing.CLAUDE_QUOTA_RETRY_WAITS), probe.await_count)
        self.assertLessEqual(sum(self.waits), 180)
        self.assertEqual("provider/runtime", admission.evidence["billing_failure_class"])
        self.assertIn("HTTP 429", admission.evidence["billing_reason"])

    async def test_tasks_queued_behind_a_lasting_refusal_share_its_answer(self):
        async def short_wait(seconds):
            self.waits.append(seconds)
            await asyncio.sleep(0.1)

        with patch.object(billing, "_claude_quota_wait", new=short_wait), self.observe(side_effect=refused()) as probe:
            admissions = await asyncio.gather(*(self.admit(f"t{i}") for i in range(6)))
        self.assertEqual([False] * 6, [a.allowed for a in admissions])
        self.assertEqual({"provider/runtime"}, {a.evidence["billing_failure_class"] for a in admissions})
        self.assertTrue(all("HTTP 429" in a.evidence["billing_reason"] for a in admissions))
        self.assertEqual(1 + len(billing.CLAUDE_QUOTA_RETRY_WAITS), probe.await_count, "one task's retries serve them all")
        self.assertEqual(len(billing.CLAUDE_QUOTA_RETRY_WAITS), len(self.waits))
        await asyncio.sleep(0.05)
        with self.observe(return_value=reading()) as probe:
            self.assertTrue((await self.admit("later")).allowed, "a later task must check afresh")
        self.assertEqual(1, probe.await_count)

    async def test_other_evidence_faults_are_not_retried_or_papered_over(self):
        with self.observe(return_value=reading()):
            await self.admit()
        self.age_saved(400)
        fault = billing.ClaudeQuotaEvidenceError("Claude quota response is malformed JSON")
        with self.observe(side_effect=fault) as probe:
            admission = await self.admit()
        self.assertFalse(admission.allowed)
        self.assertEqual((1, []), (probe.await_count, self.waits))
        self.assertIn("malformed", admission.evidence["billing_reason"])

    async def test_which_replies_count_as_a_refusal(self):
        def reply(code):
            return urllib.error.HTTPError(billing.CLAUDE_USAGE_URL, code, "x", Message(), io.BytesIO(b""))

        for fault, temporary in ((reply(429), True), (reply(500), True), (reply(503), True),
                                 (urllib.error.URLError("down"), True), (TimeoutError(), True),
                                 (reply(302), False), (reply(401), False), (reply(403), False), (reply(404), False)):
            with (self.subTest(fault=repr(fault)), patch("urllib.request.getproxies", return_value={}),
                  patch("urllib.request.OpenerDirector.open", side_effect=fault)):
                with self.assertRaises(billing.ClaudeQuotaEvidenceError) as caught:
                    await billing.observe_claude_account(timeout_s=2)
                self.assertEqual(temporary, isinstance(caught.exception, billing.ClaudeQuotaUnavailableError))


class DesktopCase(SharingCase):
    """Omarchy keeps its own reading in claude.json. It is a fallback for a refused check, nothing more."""

    def setUp(self):
        super().setUp()
        self.usage = self.root / "usage"
        self.usage.mkdir()
        self.login = self.root / "home" / ".claude" / ".credentials.json"
        self.login.parent.mkdir(parents=True)
        self.login.write_text("{}", encoding="utf-8")
        self.signed_in(3600)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env["HOME"] = str(self.root / "home")
        patcher = patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def signed_in(self, seconds_ago):
        when = time.time() - seconds_ago
        os.utime(self.login, (when, when))

    def desktop(self, age=400, session=0.11, weekly=0.5, **changes):
        now = datetime.now(timezone.utc)
        fetched = now - timedelta(seconds=age)
        data = {
            "schemaVersion": 1, "id": "claude", "limitsStale": False,
            "limitsFetchedAt": int(fetched.timestamp() * 1000), "updatedAt": now.isoformat(),
            "limits": [
                {"label": "Session (5-hour)", "percent": session, "resetsAt": (now + timedelta(hours=4)).isoformat()},
                {"label": "Weekly (7-day)", "percent": weekly, "resetsAt": (now + timedelta(days=5)).isoformat()},
            ], **changes}
        (self.usage / "claude.json").write_text(json.dumps(data), encoding="utf-8")
        return fetched

    async def refused_admit(self):
        self.waits.clear()
        with self.observe(side_effect=refused()) as probe:
            admission = await self.admit(usage_dir=self.usage)
        return admission, probe.await_count


class DesktopReadingTests(DesktopCase):
    async def test_refused_check_uses_the_desktop_reading_without_waiting(self):
        fetched = self.desktop()
        admission, probes = await self.refused_admit()
        self.assertTrue(admission.allowed, admission.evidence)
        self.assertEqual((1, []), (probes, self.waits))
        observed = datetime.fromisoformat(admission.evidence["quota_observed_at"])
        self.assertLess(abs((observed - fetched).total_seconds()), 0.01, "evidence must show when it was really read")
        self.assertEqual("desktop usage reading", admission.evidence["quota_source"])
        limits = admission.evidence["quota"]["claude"]
        self.assertAlmostEqual(11, limits["primary"]["usedPercent"])
        self.assertAlmostEqual(50, limits["secondary"]["usedPercent"])

    async def test_tasks_queued_together_make_one_check_then_share_the_desktop_reading(self):
        self.desktop()

        async def slow_refusal(**_):
            await asyncio.sleep(0.1)
            raise refused()

        with self.observe(side_effect=slow_refusal) as probe:
            admissions = await asyncio.gather(*(self.admit(f"t{i}", usage_dir=self.usage) for i in range(6)))
        self.assertEqual([True] * 6, [a.allowed for a in admissions])
        self.assertEqual((1, []), (probe.await_count, self.waits))

    async def test_a_working_check_or_ringers_own_reading_comes_first(self):
        self.desktop(session=0.9)
        with self.observe(return_value=reading(3)):
            admission = await self.admit(usage_dir=self.usage)
        self.assertEqual(3, admission.evidence["quota"]["claude"]["primary"]["usedPercent"])
        self.assertNotIn("quota_source", admission.evidence)
        self.age_saved(400)
        admission, _ = await self.refused_admit()
        self.assertEqual(3, admission.evidence["quota"]["claude"]["primary"]["usedPercent"])

    async def test_the_desktop_reading_is_not_saved_as_this_logins_own(self):
        self.desktop()
        await self.refused_admit()
        self.assertFalse(self.saved().exists())

    async def test_unsafe_desktop_readings_are_ignored(self):
        now = datetime.now(timezone.utc)
        week = {"label": "Weekly (7-day)", "percent": 0.5, "resetsAt": (now + timedelta(days=5)).isoformat()}
        for name, changes in {
            "older than the policy allows": dict(age=901), "future dated": dict(age=-60),
            "marked stale": dict(limitsStale=True), "stale flag missing": dict(limitsStale=None),
            "session used up": dict(session=1.0), "week used up": dict(weekly=1),
            "above one": dict(session=1.2), "negative": dict(session=-0.1), "true": dict(session=True),
            "text": dict(session="0.1"), "another agent": dict(id="codex"), "no windows": dict(limits=[]),
            "one window": dict(limits=[week]), "windows not a list": dict(limits={}), "repeated window": dict(limits=[week, week]),
            "no time": dict(limitsFetchedAt=None), "zero time": dict(limitsFetchedAt=0), "true time": dict(limitsFetchedAt=True),
            "huge time": dict(limitsFetchedAt=10**30),
        }.items():
            with self.subTest(name):
                self.desktop(**changes)
                admission, probes = await self.refused_admit()
                self.assertFalse(admission.allowed)
                self.assertEqual("provider/runtime", admission.evidence["billing_failure_class"])
                self.assertEqual(1 + len(billing.CLAUDE_QUOTA_RETRY_WAITS), probes)

    async def test_damaged_or_missing_file_is_ignored(self):
        for damage in ("", "{", "[]", "null", "[" * 100000):
            (self.usage / "claude.json").write_text(damage, encoding="utf-8")
            self.assertFalse((await self.refused_admit())[0].allowed, damage[:10])
        (self.usage / "claude.json").unlink()
        self.assertFalse((await self.refused_admit())[0].allowed)

    async def test_reading_taken_before_the_current_login_is_ignored(self):
        self.desktop(age=400)
        self.signed_in(200)
        self.assertFalse((await self.refused_admit())[0].allowed, "it may describe the previous account")
        self.desktop(age=100)
        self.assertTrue((await self.refused_admit())[0].allowed)

    async def test_reading_is_ignored_without_a_login_file_or_with_another_config_folder(self):
        self.desktop()
        other = self.root / "other"
        other.mkdir()
        (other / ".credentials.json").write_text("{}", encoding="utf-8")
        os.utime(other / ".credentials.json", (1, 1))
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(other)}):
            self.assertFalse((await self.refused_admit())[0].allowed)
        self.login.unlink()
        self.assertFalse((await self.refused_admit())[0].allowed)

    async def test_only_a_refusal_opens_the_fallback(self):
        self.desktop()
        with self.observe(side_effect=billing.ClaudeQuotaEvidenceError("Claude quota probe returned HTTP 403")):
            admission = await self.admit(usage_dir=self.usage)
        self.assertFalse(admission.allowed)
        with self.observe(return_value=reading(100)):
            admission = await self.admit(usage_dir=self.usage)
        self.assertFalse(admission.allowed)
        self.assertEqual("quota", admission.evidence["billing_failure_class"])


class ReportedReasonTests(DesktopCase):
    async def run_task(self, usage="no-usage", **observe):
        worker = self.root / "claude-bin"
        worker.write_text("#!/bin/sh\necho ok > out.txt\n", encoding="utf-8")
        worker.chmod(0o755)
        manifest = ringer.Manifest.from_obj({
            "run_name": "reason", "workdir": str(self.root / "work"),
            "tasks": [{"key": "one", "spec": "Write out.txt", "engine": "claude", "model": "opus",
                       "billing_route": "subscription", "max_attempts": 1,
                       "check": "test -s out.txt", "expect_files": ["out.txt"]}]})
        config = ringer.AppConfig(
            path=None, identity_default=None, state_dir=self.state, dashboard_port_base=18787, hud_port=18788,
            hud_app_path=None, allow_full_access=False,
            eval=ringer.EvalConfig(backend="jsonl", jsonl_path=self.root / "attempts.jsonl"),
            engines={"claude": ringer.EngineConfig(
                name="claude", bin=str(worker), args_template=("-m", "{model}", "-p", "{spec}"),
                full_access_args=(), sandbox_args=(), token_regex=None, model_default="opus")},
            artifact=ringer.ArtifactConfig(enabled=False, out_template="", report_template="",
                                           index_out=self.root / "index"),
            billing_policy_path=self.policy)
        runner = ringer.RingerRunner(manifest, config, "test", dashboard_enabled=False)
        errors = io.StringIO()
        with (patch.object(ringer, "validate_manifest_model_assessment", return_value={}),
              self.observe(**observe),
              patch.dict(os.environ, {"RINGER_USAGE_DIR": str(self.root / usage)}),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors)):
            code = await runner.run()
        return code, runner.runtimes[0], errors.getvalue()

    async def test_refused_check_is_not_reported_as_quota(self):
        code, task, shown = await self.run_task(side_effect=refused())
        self.assertEqual((1, "blocked", 0), (code, task.status, task.attempts))
        self.assertEqual("provider/runtime", task.failure_class)
        for text in (shown, task.setup_error):
            self.assertIn("HTTP 429", text)
            self.assertIn("could not be checked", text)
            self.assertNotIn("Quota blocked", text)
            self.assertNotIn("exhausted", text)
        self.assertIn("OpenRouter was not selected", shown)

    async def test_runner_starts_the_worker_on_the_desktop_reading(self):
        self.desktop()
        code, task, _ = await self.run_task(usage="usage", side_effect=refused())
        self.assertEqual((0, "pass", 1), (code, task.status, task.attempts), task.setup_error)
        self.assertEqual("desktop usage reading", task.billing["quota_source"])

    async def test_real_exhaustion_is_still_reported_as_quota(self):
        code, task, shown = await self.run_task(return_value=reading(100))
        self.assertEqual((1, "blocked", 0, "quota"), (code, task.status, task.attempts, task.failure_class))
        self.assertIn("Quota blocked billing admission", shown)
        self.assertIn("subscription quota exhausted", shown)


class LockTests(SharingCase):
    async def test_waiting_for_another_run_can_be_cancelled(self):
        started = asyncio.Event()

        async def hang(**_):
            started.set()
            await asyncio.sleep(30)

        with patch.object(billing, "observe_claude_account", new=hang):
            holder = asyncio.create_task(self.admit("a"))
            await asyncio.wait_for(started.wait(), 5)
            waiter = asyncio.create_task(self.admit("b"))
            await asyncio.sleep(0.1)
            began = time.monotonic()
            for task in (waiter, holder):
                task.cancel()
            await asyncio.gather(waiter, holder, return_exceptions=True)
            self.assertLess(time.monotonic() - began, 2)
        with self.observe(return_value=reading()):
            self.assertTrue((await asyncio.wait_for(self.admit("c"), 5)).allowed, "the lock must be released")


if __name__ == "__main__":
    unittest.main()
