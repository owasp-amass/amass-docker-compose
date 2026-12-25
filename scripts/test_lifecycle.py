# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the stack's start: python3 -m unittest scripts/test_lifecycle.py"""
import contextlib
import io
import json
import re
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
    """The Asset Database's image is built when the files it is made of have
    changed, and at no other start."""

    def start(self, labelled, commit=COMMIT, inspected=0, files="", wanted=""):
        """Starts with an image labelled with a commit and its files' digest,
        when those of the commit asked for have the digest wanted."""
        self.ran = []
        labels = {_lifecycle.ASSETDB_COMMIT_LABEL: labelled, _lifecycle.ASSETDB_FILES_LABEL: files}

        def run(cmd, **kwargs):
            self.ran.append(cmd)
            if cmd[:3] == ["docker", "image", "inspect"]:
                return done("" if inspected else json.dumps(labels) + "\n", inspected)
            return done()

        with mock.patch.object(_lifecycle, "run", side_effect=run), \
                mock.patch.object(_lifecycle, "compose_config_json",
                                  return_value={"services": {"assetdb": {"image": "amass-assetdb"}}}), \
                mock.patch.object(_lifecycle, "assetdb_image_files", return_value=wanted), \
                mock.patch.dict("os.environ", {"ASSETDB_SRC_SHA": commit}), \
                mock.patch("builtins.print") as said:
            _lifecycle.assetdb_build_if_stale(BASE)
            self.passed = _lifecycle.os.environ.get("ASSETDB_IMAGE_FILES")
        self.said = said.call_args[0][0]
        return [cmd for cmd in self.ran if cmd[:2] == BASE]

    def test_an_image_of_the_commit_is_left_alone(self):
        self.assertEqual(self.start(COMMIT), [])
        # and it was the image of the service that was asked about, by its label
        asked = self.ran[0]
        self.assertEqual(asked[-1], "amass-assetdb")
        self.assertIn("Labels", asked[-2])
        self.assertIn("is not built again", self.said)

    def test_a_commit_that_changes_none_of_its_files_builds_nothing(self):
        self.assertEqual(self.start("f" * 40, files="same", wanted="same"), [])
        self.assertIn("is not built again", self.said)

    def test_changed_files_are_built_and_labelled(self):
        build = [BASE + ["build", "assetdb"]]
        self.assertEqual(self.start("f" * 40, files="old", wanted="new"), build)
        self.assertEqual(self.passed, "new")
        self.assertIn("have changed", self.said)
        # an image from before the label is built once more
        self.assertEqual(self.start("f" * 40, wanted="new"), build)
        self.assertIn("does not say", self.said)

    def test_the_files_are_the_dockerfile_and_what_it_copies(self):
        files = {"Dockerfile": b"FROM postgres:18\nCOPY --chmod=755 ./a.sh b.sh /init/\n",
                 "a.sh": b"a", "b.sh": b"b"}

        def read(repository, sha, path):
            self.assertEqual((repository, sha), ("asset-db", COMMIT))
            if path not in files:
                raise _lifecycle.urllib.error.URLError("not found")
            return files[path]

        with mock.patch.object(_lifecycle, "read_source", side_effect=read):
            first = _lifecycle.assetdb_image_files(COMMIT)
            self.assertEqual(len(first), 64)
            files["README.md"] = b"another"
            self.assertEqual(_lifecycle.assetdb_image_files(COMMIT), first)
            files["b.sh"] = b"changed"
            self.assertNotEqual(_lifecycle.assetdb_image_files(COMMIT), first)
            del files["a.sh"]   # one that is not read leaves the commit to tell
            self.assertEqual(_lifecycle.assetdb_image_files(COMMIT), "")

    def test_an_image_built_again_from_the_same_source_is_the_same(self):
        source = (HERE / "_lifecycle.py").read_text()
        self.assertLess(source.index('environ["BUILDX_NO_DEFAULT_ATTESTATIONS"] = "1"'),
                        source.index('["build", "ai"]'))

    def test_another_commit_none_or_no_image_is_built(self):
        build = [BASE + ["build", "assetdb"]]
        self.assertEqual(self.start("f" * 40), build)   # asset-db has moved on
        self.assertEqual(self.start(""), build)         # an image from before the label
        self.assertEqual(self.start("", inspected=1), build)   # no image
        self.assertIn("there is no image", self.said)
        # with no commit resolved, nothing says the image is current
        self.assertEqual(self.start(COMMIT, commit=""), build)

    def test_the_start_forces_no_build_and_postal_is_built_first(self):
        source = (HERE / "_lifecycle.py").read_text()
        self.assertNotIn('"up", "-d", "--build"', source)
        # postal's own build comes before the core services start
        self.assertLess(source.index('    postal_build(base)\n'), source.index('"900"] + CORE_SERVICES'))


class PostalImage(unittest.TestCase):
    """A start goes on with the address parser it has when Docker cannot read
    its source."""

    def start(self, built, inspected=0, service=None):
        ran = []

        def run(cmd, **kwargs):
            ran.append(cmd)
            return mock.Mock(returncode=built if "build" in cmd else inspected)

        config = {"name": "amass-stack", "services": {"postal": service or {}}}
        out = io.StringIO()
        with mock.patch.object(_lifecycle, "run", side_effect=run), \
                mock.patch.object(_lifecycle, "compose_config_json", return_value=config), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                _lifecycle.postal_build(BASE)
                self.stopped = False
            except SystemExit:
                self.stopped = True
        self.said = out.getvalue()
        return ran

    def test_it_is_built_from_one_commit(self):
        compose = (HERE.parent / "compose.yaml").read_text()
        self.assertRegex(compose, r"build: https://github\.com/owasp-amass/libpostal-rest-api\.git#[0-9a-f]{40}\n")

    def test_a_build_that_works_is_all(self):
        self.assertEqual(self.start(0), [BASE + ["build", "postal"]])
        self.assertEqual((self.stopped, self.said), (False, ""))

    def test_the_earlier_image_is_used(self):
        self.assertEqual(self.start(1)[-1], ["docker", "image", "inspect", "amass-stack-postal"])
        self.assertFalse(self.stopped)
        self.assertIn("earlier start is used (amass-stack-postal)", self.said)
        self.assertEqual(self.start(1, service={"image": "postal:1"})[-1][-1], "postal:1")

    def test_without_one_the_start_stops_and_says_why(self):
        self.start(1, inspected=1)
        self.assertTrue(self.stopped)
        self.assertIn("could not reach it", self.said)


class BaseImages(unittest.TestCase):
    def test_both_dockerfiles_name_the_same_alpine_linux(self):
        for name in ("Dockerfile.ai", "Dockerfile.ai-local"):
            text = (HERE.parent / name).read_text()
            build, final = re.findall(r"^FROM (\S+)", text, re.M)
            self.assertRegex(build, r"^golang:\d+\.\d+\.\d+-alpine\d+\.\d+$")
            self.assertEqual("alpine:" + build.rpartition("-alpine")[2], final, name)

    def test_no_service_runs_whatever_is_newest(self):
        compose = (HERE.parent / "compose.yaml").read_text()
        images = re.findall(r"^\s+image: (\S+)", compose, re.M)
        self.assertIn("neo4j:5.26.35", images)
        for image in images:
            self.assertNotIn(":latest", image)
            if "/" in image or image.startswith(("neo4j", "postgres")):  # one that is pulled
                self.assertRegex(image, r":[^/]*\d")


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


class WhatIsBuilt(unittest.TestCase):
    """The tag or branch named is resolved to the commit it stands for."""

    def resolve(self, ref, lines, code=0):
        answer = "".join(f"{sha}\t{name}\n" for sha, name in lines)
        with mock.patch.object(_lifecycle, "valid_ref", return_value=True), \
                mock.patch.object(_lifecycle, "run", return_value=done(answer, code)), \
                mock.patch("sys.stderr"):
            return _lifecycle.resolve_remote_sha("amass", ref)

    def test_a_branch(self):
        self.assertEqual(self.resolve("main", [(COMMIT, "refs/heads/main")]), COMMIT)

    def test_an_annotated_tag_is_followed_to_its_commit(self):
        self.assertEqual(self.resolve("v6.0.0", [("a" * 40, "refs/tags/v6.0.0"),
                                                 (COMMIT, "refs/tags/v6.0.0^{}")]), COMMIT)

    def test_a_tag_comes_before_a_branch_of_its_name(self):
        self.assertEqual(self.resolve("v6.0.0", [("a" * 40, "refs/heads/v6.0.0"),
                                                 (COMMIT, "refs/tags/v6.0.0")]), COMMIT)

    def test_an_unknown_name_stops_the_start(self):
        for lines, code in (([], 2), ([(COMMIT, "refs/heads/other")], 0)):
            with self.assertRaises(SystemExit):
                self.resolve("nope", lines, code)

    def test_the_pinned_versions_are_built_unless_another_is_named(self):
        import argparse
        for branch, want in ((None, [("amass", "v6.0.0"), ("asset-db", "v1.0.0")]),
                             ("dev", [("amass", "dev"), ("asset-db", "dev")])):
            pins = {"AMASS_SRC_REF": "v6.0.0", "ASSETDB_SRC_REF": "v1.0.0"}
            with mock.patch.object(_lifecycle, "guard_glued_env_key"), \
                    mock.patch.object(_lifecycle, "resolve_setting", return_value=""), \
                    mock.patch.object(_lifecycle, "read_env_file", side_effect=lambda p, k: pins[k]), \
                    mock.patch.object(_lifecycle, "resolve_remote_sha", return_value=COMMIT) as asked, \
                    mock.patch.object(_lifecycle, "amass_version", return_value="v6.0.0"), \
                    mock.patch.object(_lifecycle, "set_dotenv_values"), \
                    mock.patch.dict("os.environ", {}), mock.patch("builtins.print"):
                _lifecycle.resolve_revisions(argparse.Namespace(branch=branch, local=None))
            self.assertEqual([c.args for c in asked.call_args_list], want)

    def test_versions_env_names_both(self):
        import os
        for key in ("AMASS_SRC_REF", "ASSETDB_SRC_REF"):
            ref = _lifecycle.read_env_file(_lifecycle.VERSIONS_FILE, key)
            self.assertTrue(ref, key)
            # what is released is built from releases
            if os.environ.get("GITHUB_REF_NAME") in ("main", "master"):
                self.assertRegex(ref, r"^v\d+\.\d+\.\d+$", key)


class DatabaseVersion(unittest.TestCase):
    """A database another PostgreSQL made stops the start; this release would
    show an empty one beside it."""

    def start(self, *dirs):
        import tempfile
        root = Path(tempfile.mkdtemp())
        for name in dirs:
            (root / "assetdb" / "postgres" / name).mkdir(parents=True)
        with mock.patch.object(_lifecycle, "ROOT", root), mock.patch("sys.stderr"):
            _lifecycle.check_database_version()

    def test_none_or_its_own_is_fine(self):
        self.start()
        self.start("18")
        self.start("17", "18")

    def test_another_versions_stops_the_start(self):
        for name in ("19", "PG_VERSION"):  # the second: how it was kept before 18
            with self.subTest(name), self.assertRaises(SystemExit):
                self.start(name)

    def test_a_closed_folder_is_an_older_versions(self):
        with mock.patch("os.listdir", side_effect=PermissionError), self.assertRaises(SystemExit):
            self.start("anything")


class DatabasePasswords(unittest.TestCase):
    """A new database gets passwords of its own; one that exists keeps its."""

    def first_start(self, settings, database=False):
        import tempfile
        root = Path(tempfile.mkdtemp())
        if database:
            (root / "assetdb" / "postgres" / "18").mkdir(parents=True)
        with mock.patch.object(_lifecycle, "ROOT", root), \
                mock.patch.object(_lifecycle, "resolve_setting", side_effect=lambda k, d="": settings.get(k, d)), \
                mock.patch.object(_lifecycle, "set_dotenv_values") as kept, mock.patch("builtins.print") as said:
            _lifecycle.ensure_database_passwords()
        made = kept.call_args.args[0] if kept.called else {}
        # a password is never printed
        self.assertFalse(any(v in str(said.call_args_list) for v in made.values()))
        return made

    def test_made_once_and_different(self):
        made = self.first_start({})
        self.assertEqual(sorted(made), ["AMASS_PASSWORD", "POSTGRES_PASSWORD"])
        self.assertNotEqual(made["AMASS_PASSWORD"], made["POSTGRES_PASSWORD"])
        self.assertGreaterEqual(min(map(len, made.values())), 32)

    def test_the_users_own_are_kept(self):
        self.assertEqual(sorted(self.first_start({"AMASS_PASSWORD": "mine"})), ["POSTGRES_PASSWORD"])

    def test_an_existing_database_is_left_alone(self):
        self.assertEqual(self.first_start({}, database=True), {})


if __name__ == "__main__":
    unittest.main()
