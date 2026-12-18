# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the model key check and store: python3 -m unittest scripts/test_model_keys.py"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _lifecycle  # noqa: E402

spec = importlib.util.spec_from_file_location("model_key", HERE / "model-key.py")
model_key = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model_key)

CONFIG = """options:
    ai:
        provider: anthropic
        api_key_env: EXAMPLE_MODEL_KEY
        documents:
            enabled: true
            api_key_env: DOCS_MODEL_KEY   # the document model's
    # ai:
    #   api_key_env: COMMENTED_KEY
"""


def done(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)


class ModelKeys(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        (root / "config").mkdir()
        (root / "config" / "config.yaml").write_text(CONFIG)
        p = mock.patch.object(_lifecycle, "ROOT", root)
        p.start()
        self.addCleanup(p.stop)
        self.calls = []
        self.inputs = []
        self.stored = []

        def fake_run(cmd, **kw):
            self.calls.append(cmd)
            self.inputs.append(kw.get("input"))
            if "list" in cmd:
                return done(json.dumps([{"set": "models", "source": s, "field": "apikey"} for s in self.stored]))
            return done()
        p = mock.patch.object(_lifecycle, "run", side_effect=fake_run)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(model_key, "run", side_effect=fake_run)
        p.start()
        self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {"AMASS_LLM_PROVIDER": "ollama"}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for v in ("EXAMPLE_MODEL_KEY", "DOCS_MODEL_KEY", "COMMENTED_KEY", "AMASS_LLM_API_KEY_ENV"):
            os.environ.pop(v, None)

    def test_the_configuration_names_the_variables(self):
        self.assertEqual(_lifecycle.model_key_variables(), ["EXAMPLE_MODEL_KEY", "DOCS_MODEL_KEY"])

    def test_an_exported_key_needs_no_database(self):
        os.environ["EXAMPLE_MODEL_KEY"] = "exported"
        os.environ["DOCS_MODEL_KEY"] = "exported"
        _lifecycle.check_model_keys(["docker", "compose"])
        self.assertEqual(self.calls, [])

    def test_a_stored_key_passes(self):
        self.stored = ["EXAMPLE_MODEL_KEY", "DOCS_MODEL_KEY"]
        _lifecycle.check_model_keys(["docker", "compose"])
        self.assertTrue(any("list" in c for c in self.calls))

    def test_a_key_neither_exported_nor_stored_stops_with_one_line(self):
        self.stored = ["DOCS_MODEL_KEY"]
        err = mock.patch("sys.stderr", new_callable=io.StringIO)
        stderr = err.start()
        self.addCleanup(err.stop)
        with self.assertRaises(SystemExit):
            _lifecycle.check_model_keys(["docker", "compose"])
        self.assertIn("EXAMPLE_MODEL_KEY is neither exported nor stored", stderr.getvalue())
        self.assertIn("./scripts/model-key EXAMPLE_MODEL_KEY", stderr.getvalue())
        # nothing but the database is started
        started = [c for c in self.calls if "up" in c]
        self.assertTrue(all(c[-1] == "assetdb" for c in started), started)

    def test_the_key_goes_to_the_store_on_standard_input_only(self):
        with mock.patch.object(model_key, "check_prerequisites"), \
                mock.patch.object(model_key, "ensure_secrets_key"), \
                mock.patch.object(model_key.getpass, "getpass", return_value="typed-value\n"):
            model_key.main(["EXAMPLE_MODEL_KEY"])
        cmd = self.calls[-1]
        self.assertEqual(cmd[-2:], ["model-key", "EXAMPLE_MODEL_KEY"])
        self.assertNotIn("typed-value", " ".join(cmd))
        self.assertEqual(self.inputs[-1], "typed-value\n")

    def test_from_env_takes_the_exported_value(self):
        os.environ["EXAMPLE_MODEL_KEY"] = "exported-value"
        with mock.patch.object(model_key, "check_prerequisites"), \
                mock.patch.object(model_key, "ensure_secrets_key"):
            model_key.main(["--from-env"])
        self.assertEqual(self.calls[-1][-1], "EXAMPLE_MODEL_KEY")
        self.assertEqual(self.inputs[-1], "exported-value\n")


if __name__ == "__main__":
    unittest.main()
