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


if __name__ == "__main__":
    unittest.main()
