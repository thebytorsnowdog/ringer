#!/usr/bin/env python3
"""Public re-exports listed in ringer.__all__ must exist on the module."""
from __future__ import annotations

import unittest

import ringer


class RingerAllTests(unittest.TestCase):
    def test_every_all_name_exists(self) -> None:
        missing = [name for name in ringer.__all__ if not hasattr(ringer, name)]
        self.assertEqual([], missing, f"ringer.__all__ names missing from the module: {missing}")

    def test_all_is_not_empty(self) -> None:
        self.assertTrue(ringer.__all__, "ringer.__all__ must list the public re-exports")
