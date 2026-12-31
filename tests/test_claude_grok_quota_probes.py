"""Claude Code and Grok OAuth quota probes, command checks, and fail-closed admission."""
from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.response import addinfourl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ringer
import ringer_billing as billing
from automation_discovery.manifest import _engine_block
from ringer_capabilities import NATIVE_ENGINES, command_available, provider_for_model
from ringer_costs import billing_preflight, inspect_usage_snapshot, validate_cost_policy
from ringer_delegation import route_from_table


def claude_payload(five_h=20.0, seven_d=45.0, *, reset_5h="default", reset_7d="default"):
    now = datetime.now(timezone.utc)
    r5 = (now + timedelta(hours=4)).isoformat().replace("+00:00", "Z") if reset_5h == "default" else reset_5h
    r7 = (now + timedelta(days=5)).isoformat() if reset_7d == "default" else reset_7d
    return {
        "five_hour": {"utilization": five_h, "resets_at": r5},
        "seven_day": {"utilization": seven_d, "resets_at": r7},
    }


def grok_credits_payload(usage_pct={"val": 35.0}, *, unified=False, period_type="WEEK", end="default"):
    now = datetime.now(timezone.utc)
    end_iso = (now + timedelta(days=6)).isoformat().replace("+00:00", "Z") if end == "default" else end
    return {
        "config": {
            "isUnifiedBillingUser": unified,
            "creditUsagePercent": usage_pct,
            "currentPeriod": {
                "type": period_type,
                "end": end_iso,
            },
        }
    }


def grok_monthly_payload(used=250.0, limit=1000.0, *, end="default"):
    now = datetime.now(timezone.utc)
    end_iso = (now + timedelta(days=20)).isoformat().replace("+00:00", "Z") if end == "default" else end
    return {
        "config": {
            "monthlyLimit": limit,
            "monthlyUsage": used,
            "billingPeriodEnd": end_iso,
        }
    }


async def run_transport_inline(function, *args):
    return function(*args)


class ClaudeQuotaParserTests(unittest.TestCase):
    def test_valid_five_hour_and_weekly_windows_pass_inspection(self):
        now = datetime.now(timezone.utc)
        snapshot = billing.parse_claude_quota_status(claude_payload(12.5, 62.0), now=now)
        self.assertEqual("claude", snapshot["observed_auth_mode"])
        self.assertEqual("claude", snapshot["plan_type"])
        self.assertEqual(now.isoformat(), snapshot["observed_at"])
        evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="claude")
        self.assertTrue(evidence.available, evidence.reason)
        primary, weekly = evidence.windows
        self.assertEqual(300, primary["duration_minutes"])
        self.assertEqual(10080, weekly["duration_minutes"])
        self.assertAlmostEqual(12.5, primary["used_percent"])
        self.assertAlmostEqual(62.0, weekly["used_percent"])

    def test_idle_zero_percent_null_or_empty_reset_sets_future_window(self):
        now = datetime(2026, 12, 2, 22, 0, tzinfo=timezone.utc)
        for empty_reset in (None, ""):
            with self.subTest(empty_reset=empty_reset):
                payload = claude_payload(0, 15.0, reset_5h=empty_reset)
                snapshot = billing.parse_claude_quota_status(payload, now=now)
                primary = snapshot["rateLimitsByLimitId"]["claude"]["primary"]
                self.assertEqual(0.0, primary["used_percent"] if "used_percent" in primary else primary["usedPercent"])
                self.assertEqual(int(now.timestamp()) + 300 * 60, primary["resetsAt"])
                evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="claude")
                self.assertTrue(evidence.available, evidence.reason)

    def test_nonzero_utilization_with_null_reset_is_rejected(self):
        with self.assertRaisesRegex(billing.ClaudeQuotaEvidenceError, "resets_at"):
            billing.parse_claude_quota_status(claude_payload(5.0, 10.0, reset_5h=None))

    def test_epoch_seconds_and_milliseconds_resets_are_accepted(self):
        now = datetime(2026, 12, 2, 22, 0, tzinfo=timezone.utc)
        sec_reset = int((now + timedelta(hours=3)).timestamp())
        ms_reset = int((now + timedelta(days=4)).timestamp() * 1000)
        snapshot = billing.parse_claude_quota_status(
            claude_payload(10, 20, reset_5h=sec_reset, reset_7d=ms_reset),
            now=now,
        )
        evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="claude")
        self.assertTrue(evidence.available, evidence.reason)

    def test_exhausted_100_percent_window_is_blocked_by_snapshot_inspection(self):
        for pair in ((100, 30), (25, 100), (100.0, 100.0)):
            with self.subTest(pair=pair):
                snapshot = billing.parse_claude_quota_status(claude_payload(*pair))
                evidence = inspect_usage_snapshot(snapshot, limit_key="claude")
                self.assertFalse(evidence.available)
                self.assertIn("quota exhausted", evidence.reason)
                self.assertIn("no automatic route switch", evidence.reason)

    def test_claude_requires_secondary_weekly_window_in_snapshot_inspection(self):
        now = datetime.now(timezone.utc)
        snapshot = billing.parse_claude_quota_status(claude_payload(10, 20), now=now)
        snapshot["rateLimitsByLimitId"]["claude"]["secondary"] = None
        evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="claude")
        self.assertFalse(evidence.available)
        self.assertIn("Claude weekly quota window is missing", evidence.reason)

    def test_malformed_or_expired_claude_payloads_are_rejected(self):
        past = "2020-01-01T00:00:00Z"
        for bad in (
            None,
            [],
            "invalid",
            {},
            {"error": {"message": "unauthorized"}},
            {"five_hour": {"utilization": 10, "resets_at": "2099-01-01T00:00:00Z"}},
            {"seven_day": {"utilization": 10, "resets_at": "2099-01-01T00:00:00Z"}},
            claude_payload(-1, 10),
            claude_payload(10, 101),
            claude_payload(True, 10),
            claude_payload("10", 10),
            claude_payload(float("nan"), 10),
            claude_payload(float("inf"), 10),
            claude_payload(10, 20, reset_5h=past),
            claude_payload(10, 20, reset_7d="2026-12-10"),
            claude_payload(10, 20, reset_5h=True),
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(billing.ClaudeQuotaEvidenceError):
                    billing.parse_claude_quota_status(bad)


class GrokQuotaParserTests(unittest.TestCase):
    def test_valid_weekly_credits_window_passes_inspection(self):
        now = datetime.now(timezone.utc)
        for raw_pct, expected in (({"val": 42.5}, 42.5), (18, 18.0), (None, 0.0)):
            with self.subTest(raw_pct=raw_pct):
                snapshot = billing.parse_grok_quota_status(
                    grok_credits_payload(raw_pct, unified=False), now=now
                )
                self.assertEqual("grok", snapshot["observed_auth_mode"])
                self.assertIsNone(snapshot["rateLimitsByLimitId"]["grok"]["secondary"])
                evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="grok")
                self.assertTrue(evidence.available, evidence.reason)
                self.assertEqual(1, len(evidence.windows))
                self.assertEqual(10080, evidence.windows[0]["duration_minutes"])
                self.assertAlmostEqual(expected, evidence.windows[0]["used_percent"])

    def test_unified_monthly_fallback_and_dual_window_pass_inspection(self):
        now = datetime.now(timezone.utc)
        snapshot = billing.parse_grok_quota_status(
            grok_credits_payload(None, unified=True),
            grok_monthly_payload(used=250, limit=1000),
            now=now,
        )
        self.assertIsNone(snapshot["rateLimitsByLimitId"]["grok"]["secondary"])
        evidence = inspect_usage_snapshot(snapshot, now=now, limit_key="grok")
        self.assertTrue(evidence.available, evidence.reason)
        self.assertEqual(43200, evidence.windows[0]["duration_minutes"])
        self.assertAlmostEqual(25.0, evidence.windows[0]["used_percent"])

        dual = billing.parse_grok_quota_status(
            grok_credits_payload({"val": 15.0}, unified=True),
            grok_monthly_payload(used=500, limit=1000),
            now=now,
        )
        dual_evidence = inspect_usage_snapshot(dual, now=now, limit_key="grok")
        self.assertTrue(dual_evidence.available, dual_evidence.reason)
        primary, secondary = dual_evidence.windows
        self.assertEqual(10080, primary["duration_minutes"])
        self.assertAlmostEqual(15.0, primary["used_percent"])
        self.assertEqual(43200, secondary["duration_minutes"])
        self.assertAlmostEqual(50.0, secondary["used_percent"])

    def test_exhausted_100_percent_grok_windows_are_blocked(self):
        weekly_full = billing.parse_grok_quota_status(grok_credits_payload({"val": 100}))
        ev_weekly = inspect_usage_snapshot(weekly_full, limit_key="grok")
        self.assertFalse(ev_weekly.available)
        self.assertIn("quota exhausted", ev_weekly.reason)

        monthly_full = billing.parse_grok_quota_status(
            grok_credits_payload(None, unified=True),
            grok_monthly_payload(used=1000, limit=1000),
        )
        ev_monthly = inspect_usage_snapshot(monthly_full, limit_key="grok")
        self.assertFalse(ev_monthly.available)
        self.assertIn("quota exhausted", ev_monthly.reason)

    def test_expired_and_malformed_grok_payloads_are_rejected(self):
        past = "2020-01-01T00:00:00Z"
        for credits_bad, monthly_bad in (
            (None, None),
            ({}, None),
            ({"error": "bad"}, None),
            (grok_credits_payload({"val": 10}, end=past), None),
            (grok_credits_payload({"val": -5}), None),
            (grok_credits_payload({"val": 105}), None),
            (grok_credits_payload(True), None),
            (grok_credits_payload(None, unified=True), None),
            (grok_credits_payload(None, unified=True), grok_monthly_payload(used=10, limit=100, end=past)),
        ):
            with self.subTest(credits_bad=credits_bad, monthly_bad=monthly_bad):
                with self.assertRaises(billing.GrokQuotaEvidenceError):
                    billing.parse_grok_quota_status(credits_bad, monthly_bad)


class OAuthCredentialAndTransportTests(unittest.IsolatedAsyncioTestCase):
    def test_claude_credentials_file_keychain_and_redaction(self):
        oauth_fixture = "fixture-claude-oauth"
        env_fixture = "fixture-anthropic-unused"
        future_ms = int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp() * 1000)
        valid_json = json.dumps({"claudeAiOauth": {"accessToken": oauth_fixture, "expiresAt": future_ms}})
        with (
            patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/fixture/claude", "ANTHROPIC_API_KEY": env_fixture}),
            patch.object(Path, "read_text", autospec=True, return_value=valid_json) as read_file,
        ):
            self.assertEqual(oauth_fixture, billing._read_claude_access_token(timeout_s=2))
            read_file.assert_called_once_with(Path("/fixture/claude/.credentials.json"), encoding="utf-8")

        past_ms = int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp() * 1000)
        expired_json = json.dumps({"claudeAiOauth": {"accessToken": oauth_fixture, "expiresAt": past_ms}})
        with (
            patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/fixture/claude", "ANTHROPIC_API_KEY": env_fixture}),
            patch.object(Path, "read_text", autospec=True, return_value=expired_json),
        ):
            with self.assertRaises(billing.AccountEvidenceError) as ctx:
                billing._read_claude_access_token(timeout_s=2)
            self.assertIn("expired", str(ctx.exception))
            self.assertNotIn(oauth_fixture, str(ctx.exception))
            self.assertNotIn(env_fixture, str(ctx.exception))

        with (
            patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/fixture/claude", "ANTHROPIC_API_KEY": env_fixture}),
            patch.object(Path, "read_text", side_effect=FileNotFoundError),
            patch.object(billing.sys, "platform", "darwin"),
            patch.object(
                billing.subprocess,
                "check_output",
                return_value=json.dumps({"claudeAiOauth": {"accessToken": oauth_fixture}}),
            ) as keychain,
        ):
            self.assertEqual(oauth_fixture, billing._read_claude_access_token(timeout_s=2))
            self.assertEqual("security", keychain.call_args.args[0][0])

    def test_grok_auth_json_expiry_and_redaction(self):
        oauth_fixture = "fixture-grok-oauth"
        env_fixture = "fixture-xai-unused"
        future_iso = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
        valid_json = json.dumps({"https://api.x.ai": {"key": oauth_fixture, "expires_at": future_iso}})
        with (
            patch.dict(os.environ, {"GROK_HOME": "/fixture/grok", "XAI_API_KEY": env_fixture, "GROK_API_KEY": env_fixture}),
            patch.object(Path, "read_text", autospec=True, return_value=valid_json) as read_file,
        ):
            self.assertEqual(oauth_fixture, billing._read_grok_access_token(timeout_s=2))
            read_file.assert_called_once_with(Path("/fixture/grok/auth.json"), encoding="utf-8")

        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        expired_json = json.dumps({"default": {"key": oauth_fixture, "expires_at": past_iso}})
        with (
            patch.dict(os.environ, {"GROK_HOME": "/fixture/grok", "XAI_API_KEY": env_fixture}),
            patch.object(Path, "read_text", autospec=True, return_value=expired_json),
        ):
            with self.assertRaises(billing.AccountEvidenceError) as ctx:
                billing._read_grok_access_token(timeout_s=2)
            self.assertIn("expired", str(ctx.exception))
            self.assertNotIn(oauth_fixture, str(ctx.exception))
            self.assertNotIn(env_fixture, str(ctx.exception))

    async def test_claude_and_grok_transport_headers_and_no_redirect(self):
        seen_urls: list[str] = []

        def claude_reply(handler, connection, request, **kwargs):
            seen_urls.append(request.full_url)
            self.assertEqual("Bearer claude-fixture-token", request.get_header("Authorization"))
            self.assertEqual("oauth-2025-04-20", request.get_header("Anthropic-beta"))
            response = addinfourl(
                io.BytesIO(json.dumps(claude_payload(15, 35)).encode()),
                Message(),
                request.full_url,
                200,
            )
            response.msg = HTTPStatus(200).phrase
            return response

        with (
            patch.object(billing, "_read_claude_access_token", return_value="claude-fixture-token"),
            patch.object(billing.asyncio, "to_thread", new=run_transport_inline),
            patch("urllib.request.getproxies", return_value={}),
            patch("urllib.request.AbstractHTTPHandler.do_open", autospec=True, side_effect=claude_reply),
        ):
            snap = await billing.observe_claude_account(timeout_s=2)
        self.assertEqual([billing.CLAUDE_USAGE_URL], seen_urls)
        self.assertEqual("claude", snap["observed_auth_mode"])
        self.assertNotIn("claude-fixture-token", json.dumps(snap))

        seen_grok: list[str] = []

        def grok_unified_reply(handler, connection, request, **kwargs):
            seen_grok.append(request.full_url)
            self.assertEqual("Bearer grok-fixture-token", request.get_header("Authorization"))
            body = (
                grok_credits_payload(None, unified=True)
                if "format=credits" in request.full_url
                else grok_monthly_payload(used=100, limit=500)
            )
            response = addinfourl(io.BytesIO(json.dumps(body).encode()), Message(), request.full_url, 200)
            response.msg = HTTPStatus(200).phrase
            return response

        with (
            patch.object(billing, "_read_grok_access_token", return_value="grok-fixture-token"),
            patch.object(billing.asyncio, "to_thread", new=run_transport_inline),
            patch("urllib.request.getproxies", return_value={}),
            patch("urllib.request.AbstractHTTPHandler.do_open", autospec=True, side_effect=grok_unified_reply),
        ):
            gsnap = await billing.observe_grok_account(timeout_s=2)
        self.assertEqual([billing.GROK_CREDITS_URL, billing.GROK_MONTHLY_URL], seen_grok)
        self.assertAlmostEqual(20.0, gsnap["rateLimitsByLimitId"]["grok"]["primary"]["usedPercent"])

        def redirect_reply(handler, connection, request, **kwargs):
            headers = Message()
            headers["Location"] = "https://attacker.invalid/collect"
            response = addinfourl(io.BytesIO(b""), headers, request.full_url, 302)
            response.msg = "Found"
            return response

        with (
            patch.object(billing, "_read_claude_access_token", return_value="claude-fixture-token"),
            patch.object(billing.asyncio, "to_thread", new=run_transport_inline),
            patch("urllib.request.getproxies", return_value={}),
            patch("urllib.request.AbstractHTTPHandler.do_open", autospec=True, side_effect=redirect_reply),
        ):
            with self.assertRaisesRegex(billing.ClaudeQuotaEvidenceError, "HTTP 302"):
                await billing.observe_claude_account(timeout_s=2)


class CommandAndEndToEndAdmissionTests(unittest.IsolatedAsyncioTestCase):
    def test_routing_manifest_and_command_enforcement(self):
        self.assertEqual(("codex", "grok", "gemini", "claude"), NATIVE_ENGINES)
        self.assertEqual("anthropic", provider_for_model("fable"))
        self.assertEqual("anthropic", provider_for_model("claude-opus-4-6"))
        route = route_from_table(
            engine="auto", model="fable", billing_route=None, task_class="consequential",
            allowance=None, configured_engines={"claude", "codex"}, policy=None,
        )
        self.assertEqual("claude", route.engine)
        self.assertEqual("subscription", route.billing_route)
        block = _engine_block("fable", "consequential")
        self.assertEqual("claude", block["engine"])
        self.assertEqual("subscription", block["billing_route"])

        spec = "Mention --api-key and ANTHROPIC_API_KEY= in prompt prose only"
        self.assertEqual(
            ["claude", "--model", "opus", "-p", spec],
            billing.enforce_claude_command(["claude", "--model", "opus", "-p", spec], "opus", spec),
        )
        self.assertEqual(
            ["grok", "-p", spec, "-m", "grok-4.7"],
            billing.enforce_grok_command(["grok", "-p", spec, "-m", "grok-4.7"], "grok-4.7", spec),
        )
        for bad_claude in (
            ["claude", "--api-key", "sk-1", "-m", "opus", spec],
            ["claude", "ANTHROPIC_API_KEY=sk-1", "-m", "opus", spec],
            ["claude", "-m", "sonnet", spec],
            ["claude", spec],
        ):
            with self.assertRaises(ValueError):
                billing.enforce_claude_command(bad_claude, "opus", spec)
        for bad_grok in (
            ["grok", "--api-key=xai-1", "-m", "grok-4.7", spec],
            ["grok", "XAI_API_KEY=xai-1", "-m", "grok-4.7", spec],
            ["grok", "GROK_API_KEY=xai-1", "-m", "grok-4.7", spec],
            ["grok", "-m", "grok-4.7", "wrong-spec"],
        ):
            with self.assertRaises(ValueError):
                billing.enforce_grok_command(bad_grok, "grok-4.7", spec)

        with tempfile.TemporaryDirectory() as tmp:
            fake_claude = Path(tmp) / "claude-bin"
            fake_claude.write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertTrue(command_available("claude", {"RINGER_CLAUDE_BIN": str(fake_claude), "PATH": ""}))

    def test_validate_cost_policy_auth_modes_and_preflight(self):
        default_policy = validate_cost_policy({})
        self.assertEqual(["chatgpt"], default_policy["subscription_auth_modes"])
        all_four = validate_cost_policy(
            {"subscription_auth_modes": ["chatgpt", "antigravity", "claude", "grok"]}
        )
        self.assertEqual(
            ["antigravity", "chatgpt", "claude", "grok"],
            all_four["subscription_auth_modes"],
        )
        with self.assertRaisesRegex(ValueError, "chatgpt, antigravity, claude or grok"):
            validate_cost_policy({"subscription_auth_modes": ["openrouter"]})

        now = datetime.now(timezone.utc)
        csnap = billing.parse_claude_quota_status(claude_payload(10, 20), now=now)
        self.assertFalse(
            billing_preflight(
                engine="claude", model="opus", policy=default_policy,
                observed_auth_mode="claude", usage_snapshot=csnap,
                billing_route="subscription", now=now,
            ).allow
        )
        self.assertTrue(
            billing_preflight(
                engine="claude", model="opus", policy=all_four,
                observed_auth_mode="claude", usage_snapshot=csnap,
                billing_route="subscription", now=now,
            ).allow
        )

    async def test_admit_end_to_end_for_claude_and_grok_without_openrouter_fallback(self):
        # Keep the admitted fixture out of the later exhaustion check in the same state directory.
        self.enterContext(patch.object(
            billing, "_read_claude_access_token", side_effect=billing.AccountEvidenceError("no fixture login"),
        ))
        secret = "top-secret-api-credential-do-not-echo"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            taskdir = root / "task"
            taskdir.mkdir()
            state_dir = root / "state"
            policy_path = root / "cost-policy.json"

            def write_policy(modes):
                policy_path.write_text(
                    json.dumps({
                        "monthly_api_cap_gbp": "5",
                        "run_api_cap_gbp": "5",
                        "automatic_paid_fallback": False,
                        "subscription_auth_modes": list(modes),
                        "fx": {"usd_to_gbp": "0.8", "dated": datetime.now(timezone.utc).strftime("%Y-%m-%d")},
                    }),
                    encoding="utf-8",
                )

            claude_ok = billing.parse_claude_quota_status(claude_payload(25, 40))
            grok_ok = billing.parse_grok_quota_status(grok_credits_payload({"val": 30}))
            claude_full = billing.parse_claude_quota_status(claude_payload(100, 40))
            grok_full = billing.parse_grok_quota_status(grok_credits_payload({"val": 100}))

            # 1. Omitted from subscription_auth_modes -> blocked before probing
            write_policy(["chatgpt"])
            for engine, model, cmd in (
                ("claude", "opus", ["claude", "-m", "opus", "-p", "do work"]),
                ("grok", "grok-4.7", ["grok", "-m", "grok-4.7", "-p", "do work"]),
            ):
                with (
                    patch.object(billing, "observe_claude_account", new=AsyncMock(return_value=claude_ok)) as c_mock,
                    patch.object(billing, "observe_grok_account", new=AsyncMock(return_value=grok_ok)) as g_mock,
                    patch.dict(os.environ, {"ANTHROPIC_API_KEY": secret, "XAI_API_KEY": secret, "GROK_API_KEY": secret}),
                ):
                    adm, _ = await billing.admit(
                        policy_path=policy_path, engine=engine, binary=engine, model=model,
                        route="subscription", allowance=None, command=cmd, spec="do work",
                        taskdir=taskdir, state_dir=state_dir, run_id="r1", task_key="t1", attempt=1,
                    )
                    self.assertFalse(adm.allowed)
                    self.assertEqual("permission", adm.evidence["billing_failure_class"])
                    self.assertIn("subscription_auth_modes", adm.evidence["billing_reason"])
                    self.assertIn("OpenRouter was not selected", adm.evidence["billing_reason"])
                    self.assertNotIn(secret, json.dumps(adm.evidence))
                    c_mock.assert_not_awaited()
                    g_mock.assert_not_awaited()

            # 2. Enabled in subscription_auth_modes -> admitted with observed OAuth quota
            write_policy(["chatgpt", "claude", "grok"])
            for engine, model, cmd, expected_auth in (
                ("claude", "fable", ["claude", "--model", "fable", "-p", "do work"], "claude"),
                ("grok", "grok-4.7", ["grok", "-m", "grok-4.7", "-p", "do work"], "grok"),
            ):
                with (
                    patch.object(billing, "observe_claude_account", new=AsyncMock(return_value=claude_ok)),
                    patch.object(billing, "observe_grok_account", new=AsyncMock(return_value=grok_ok)),
                ):
                    adm, out_cmd = await billing.admit(
                        policy_path=policy_path, engine=engine, binary=engine, model=model,
                        route="subscription", allowance=None, command=cmd, spec="do work",
                        taskdir=taskdir, state_dir=state_dir, run_id="r2", task_key="t1", attempt=1,
                    )
                self.assertTrue(adm.allowed, adm.evidence)
                self.assertEqual("ADMITTED", adm.evidence["billing_status"])
                self.assertEqual(expected_auth, adm.evidence["observed_auth_mode"])
                self.assertEqual("not_applicable", adm.evidence["reservation_status"])
                self.assertEqual(cmd, out_cmd)
                self.assertFalse((state_dir / "cost-reservations.json").exists())

            # 3. API route refused on both engines even when enabled
            for engine, model, cmd in (
                ("claude", "opus", ["claude", "-m", "opus", "-p", "do work"]),
                ("grok", "grok-4.7", ["grok", "-m", "grok-4.7", "-p", "do work"]),
            ):
                adm, _ = await billing.admit(
                    policy_path=policy_path, engine=engine, binary=engine, model=model,
                    route="api", allowance=0.25, command=cmd, spec="do work",
                    taskdir=taskdir, state_dir=state_dir, run_id="r3", task_key="t1", attempt=1,
                )
                self.assertFalse(adm.allowed)
                self.assertIn("no API-key route", adm.evidence["billing_reason"])
                self.assertIn("OpenRouter was not selected", adm.evidence["billing_reason"])

            # 4. Quota exhaustion blocks runner cleanly with zero paid fallback or ledger reservation
            paid_marker = root / "paid-ran"
            paid_bin = root / "openrouter-bin"
            paid_bin.write_text(f"#!/bin/sh\necho paid > {paid_marker}\n", encoding="utf-8")
            paid_bin.chmod(0o755)
            for engine, model in (("claude", "opus"), ("grok", "grok-4.7")):
                worker_bin = root / f"{engine}-bin"
                worker_bin.write_text("#!/bin/sh\nprintf 'ok\\n' > out.txt\n", encoding="utf-8")
                worker_bin.chmod(0o755)
                manifest = ringer.Manifest.from_obj({
                    "run_name": f"{engine}-exhausted",
                    "workdir": str(root / "work" / engine),
                    "tasks": [{
                        "key": "one", "spec": "Write out.txt", "engine": engine, "model": model,
                        "billing_route": "subscription", "max_attempts": 1,
                        "check": "test -s out.txt", "expect_files": ["out.txt"],
                    }],
                })
                config = ringer.AppConfig(
                    path=None, identity_default=None, state_dir=state_dir,
                    dashboard_port_base=18787, hud_port=18788, hud_app_path=None,
                    allow_full_access=False,
                    eval=ringer.EvalConfig(backend="jsonl", jsonl_path=root / "attempts.jsonl"),
                    engines={
                        engine: ringer.EngineConfig(
                            name=engine, bin=str(worker_bin), args_template=("-m", "{model}", "-p", "{spec}"),
                            full_access_args=(), sandbox_args=(), token_regex=None, model_default=model,
                        ),
                        "openrouter": ringer.EngineConfig(
                            name="openrouter", bin=str(paid_bin), args_template=("{spec}",),
                            full_access_args=(), sandbox_args=(), token_regex=None,
                            model_default="openrouter/z-ai/glm-5.3-flash",
                        ),
                    },
                    artifact=ringer.ArtifactConfig(
                        enabled=False, out_template="", report_template="", index_out=root / "index",
                    ),
                    billing_policy_path=policy_path,
                )
                runner = ringer.RingerRunner(manifest, config, "test", dashboard_enabled=False)
                stderr = io.StringIO()
                with (
                    patch.object(ringer, "validate_manifest_model_assessment", return_value={}),
                    patch.object(billing, "observe_claude_account", new=AsyncMock(return_value=claude_full)),
                    patch.object(billing, "observe_grok_account", new=AsyncMock(return_value=grok_full)),
                    patch.dict(os.environ, {
                        "RINGER_USAGE_DIR": str(root / "empty-usage"),
                        "ANTHROPIC_API_KEY": secret,
                        "XAI_API_KEY": secret,
                    }),
                    redirect_stdout(io.StringIO()),
                    redirect_stderr(stderr),
                ):
                    rc = await runner.run()
                self.assertEqual(1, rc)
                rt = runner.runtimes[0]
                self.assertEqual("blocked", rt.status)
                self.assertEqual("quota", rt.failure_class)
                self.assertEqual(engine, rt.task.engine)
                self.assertEqual(0, rt.attempts)
                self.assertIn("OpenRouter was not selected", stderr.getvalue())
                self.assertNotIn(secret, stderr.getvalue())
                self.assertFalse(paid_marker.exists())
                self.assertFalse((state_dir / "cost-reservations.json").exists())


if __name__ == "__main__":
    unittest.main()
