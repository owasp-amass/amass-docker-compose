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


class AmassImageName(unittest.TestCase):
    """The image is named after the version of the Amass source built."""

    def checkout(self, text):
        import tempfile
        root = Path(tempfile.mkdtemp())
        path = root / _lifecycle.AMASS_VERSION_FILE
        path.parent.mkdir(parents=True)
        path.write_text(text)
        return str(root)

    def test_a_local_checkouts_version(self):
        local = self.checkout('package afmt\n\nvar (\n\tVersion = "v5.1.3"\n)\n')
        self.assertEqual(_lifecycle.amass_version(local, "local"), "v5.1.3")

    def test_a_commits_version(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'const x = 1\nvar Version = "v5.2.0"\n'
        with mock.patch.object(_lifecycle.urllib.request, "urlopen", return_value=resp) as urlopen:
            self.assertEqual(_lifecycle.amass_version("", COMMIT), "v5.2.0")
        self.assertIn(f"/owasp-amass/amass/{COMMIT}/internal/afmt/print.go", urlopen.call_args[0][0])

    def test_dev_when_unread_or_unusable(self):
        with mock.patch("builtins.print"):
            with mock.patch.object(_lifecycle.urllib.request, "urlopen",
                                   side_effect=_lifecycle.urllib.error.URLError("offline")):
                self.assertEqual(_lifecycle.amass_version("", COMMIT), "dev")
            self.assertEqual(_lifecycle.amass_version(self.checkout('Version = "v5 beta"\n'), "local"), "dev")
            self.assertEqual(_lifecycle.amass_version(self.checkout("package afmt\n"), "local"), "dev")

    def test_the_version_is_kept_for_later_commands(self):
        import argparse
        args = argparse.Namespace(branch=None, local=None)
        with mock.patch.object(_lifecycle, "guard_glued_env_key"), \
                mock.patch.object(_lifecycle, "resolve_setting", side_effect=lambda k, d="": d), \
                mock.patch.object(_lifecycle, "resolve_remote_sha", return_value=COMMIT), \
                mock.patch.object(_lifecycle, "amass_version", return_value="v5.1.3"), \
                mock.patch.object(_lifecycle, "set_dotenv_values") as kept, \
                mock.patch.dict("os.environ", {}), mock.patch("builtins.print"):
            _lifecycle.resolve_revisions(args)
        kept.assert_called_with({"AMASS_VERSION": "v5.1.3"})
