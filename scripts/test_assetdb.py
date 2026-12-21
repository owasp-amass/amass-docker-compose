# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the query statistics: python3 -m unittest scripts/test_assetdb.py"""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _assetdb  # noqa: E402

BASE = ["docker", "compose"]


class QueryStats(unittest.TestCase):
    """pg_stat_statements is created inside the assetdb service as the
    superuser, from the service's own settings; a failure does not stop the
    start."""

    def test_the_command_runs_in_the_service_with_its_own_settings(self):
        cmd = _assetdb.query_stats_command(BASE)
        self.assertEqual(cmd[:5], BASE + ["exec", "-T", "assetdb"])
        script = cmd[-1]
        self.assertIn('-U postgres -d "$AMASS_DB"', script)
        self.assertIn("CREATE EXTENSION IF NOT EXISTS pg_stat_statements", script)
        self.assertIn('GRANT pg_read_all_stats TO \\"$AMASS_USER\\"', script)
        self.assertNotIn("PASSWORD", script)

    def test_a_failure_is_told_and_the_start_goes_on(self):
        def run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="permission denied")
        with mock.patch("builtins.print") as said:
            self.assertFalse(_assetdb.enable_query_stats(BASE, run))
        self.assertIn("permission denied", said.call_args[0][0])

        ok = lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")  # noqa: E731
        self.assertTrue(_assetdb.enable_query_stats(BASE, ok))


class ComposeLoadsIt(unittest.TestCase):
    def test_the_assetdb_service_starts_postgres_with_it(self):
        compose = (HERE.parent / "compose.yaml").read_text()
        self.assertIn("shared_preload_libraries=pg_stat_statements", compose)


if __name__ == "__main__":
    unittest.main()
