# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the stack's start: python3 -m unittest scripts/test_lifecycle.py"""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _lifecycle  # noqa: E402

BASE = ["docker", "compose"]
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def done(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)


class AssetDatabaseImage(unittest.TestCase):
    """The Asset Database's image is built when asset-db's commit is another
    than the one it was built from, and at no other start."""

    def start(self, labelled, commit=COMMIT, inspected=0):
        self.ran = []

        def run(cmd, **kwargs):
            self.ran.append(cmd)
            if cmd[:3] == ["docker", "image", "inspect"]:
                return done(labelled + "\n", inspected)
            return done()

        with mock.patch.object(_lifecycle, "run", side_effect=run), \
                mock.patch.object(_lifecycle, "compose_config_json",
                                  return_value={"services": {"assetdb": {"image": "amass-assetdb"}}}), \
                mock.patch.dict("os.environ", {"ASSETDB_SRC_SHA": commit}), \
                mock.patch("builtins.print"):
            _lifecycle.assetdb_build_if_stale(BASE)
        return [cmd for cmd in self.ran if cmd[:2] == BASE]

    def test_an_image_of_the_commit_is_left_alone(self):
        self.assertEqual(self.start(COMMIT), [])
        # and it was the image of the service that was asked about, by its label
        asked = self.ran[0]
        self.assertEqual(asked[-1], "amass-assetdb")
        self.assertIn(_lifecycle.ASSETDB_COMMIT_LABEL, asked[-2])

    def test_another_commit_none_or_no_image_is_built(self):
        build = [BASE + ["build", "assetdb"]]
        self.assertEqual(self.start("f" * 40), build)   # asset-db has moved on
        self.assertEqual(self.start(""), build)         # an image from before the label
        self.assertEqual(self.start("", inspected=1), build)   # no image
        # with no commit resolved, nothing says the image is current
        self.assertEqual(self.start(COMMIT, commit=""), build)

    def test_the_start_forces_no_build_and_postal_is_built_as_before(self):
        source = (HERE / "_lifecycle.py").read_text()
        self.assertNotIn('"up", "-d", "--build"', source)
        # postal's own build comes before the core services start
        self.assertLess(source.index('["build", "postal"]'), source.index('"900"] + CORE_SERVICES'))


if __name__ == "__main__":
    unittest.main()
