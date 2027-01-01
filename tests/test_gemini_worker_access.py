from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engines import gemini_worker as worker

BYPASS = "--dangerously-skip-permissions"


class GeminiWorkerAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        env = patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def build(self, *flags: str) -> list[str]:
        cmd, _env, _cwd = worker.build_exec_args(["--cwd", self.temp.name, *flags, "-p", "hello"])
        return cmd

    def test_default_does_not_bypass_permissions(self):
        cmd = self.build()
        self.assertNotIn(BYPASS, cmd)
        self.assertEqual("accept-edits", cmd[cmd.index("--mode") + 1])

    def test_skip_permissions_flag_opts_in(self):
        cmd = self.build("--skip-permissions")
        self.assertIn(BYPASS, cmd)
        self.assertNotIn("--mode", cmd)
        self.assertNotIn("--skip-permissions", cmd)

    def test_raw_bypass_in_extra_args_requires_opt_in(self):
        cmd = self.build(BYPASS)
        self.assertNotIn(BYPASS, cmd)

    def test_strips_host_and_api_key_env_vars_preserving_home_and_unrelated(self):
        live_t3_host_env = {
            "GEMINI_API_KEY": "secret-gemini",
            "GOOGLE_API_KEY": "secret-google",
            "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1",
            "AGY_ACP_FORCE_FILE_STORAGE": "1",
            "GEMINI_HOME": "/tmp/t3-provider",
            "ANTIGRAVITY_APP_DATA_DIR": "/tmp/t3-provider/antigravity-acp",
            "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:42000",
            "ANTIGRAVITY_LS_VERSION": "1.6.5",
            "ANTIGRAVITY_AGENTAPI_EXE": "/usr/bin/agy",
            "ANTIGRAVITY_CSRF_TOKEN": "csrf-token",
            "ANTIGRAVITY_AGENT": "1",
            "ANTIGRAVITY_CONVERSATION_ID": "conv-1",
            "ANTIGRAVITY_ROOT_CONVERSATION_ID": "conv-0",
            "ANTIGRAVITY_TRAJECTORY_ID": "traj-1",
            "ANTIGRAVITY_SOURCE_METADATA": "meta",
            "SSH_CONNECTION": "127.0.0.1 0 127.0.0.1 0",
            "RINGER_KEEP_TEST_VAR": "keep",
        }
        with patch.dict(os.environ, live_t3_host_env):
            _cmd, env, _cwd = worker.build_exec_args(["--cwd", self.temp.name, "-p", "hello"])
        for name in live_t3_host_env:
            if name == "RINGER_KEEP_TEST_VAR":
                continue
            self.assertNotIn(name, env)
        self.assertEqual(str(self.home), env["HOME"])
        self.assertEqual("keep", env["RINGER_KEEP_TEST_VAR"])

    def test_preserves_real_ssh_connection(self):
        real_ssh = "192.0.2.10 54321 192.0.2.20 22"
        with patch.dict(os.environ, {"SSH_CONNECTION": real_ssh}):
            _cmd, env, _cwd = worker.build_exec_args(["--cwd", self.temp.name, "-p", "hello"])
        self.assertEqual(real_ssh, env.get("SSH_CONNECTION"))


if __name__ == "__main__":
    unittest.main()
