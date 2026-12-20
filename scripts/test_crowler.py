# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the CROWler's preparation: python3 -m unittest scripts/test_crowler.py"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _crowler  # noqa: E402
import _lifecycle  # noqa: E402

# The shape of the maintainer's configuration: annotated, with the same key
# in more than one place.
BASE = """version: 1.0.0
# crawler settings
crawler:
  workers: 3
  interval: "2"
  processing_timeout: "20 minutes"
  # Save a screenshot per seed/source page
  source_screenshot: false
  full_site_screenshot: false
  max_depth: 3
  # Limit links per page
  max_links: 100
  max_sources: 1
  #max_links: 0
  #max_sources: 0
  delay: "2"
  request_images: true
  # keep page text
  collect_content: true
  collect_keywords: true
  collect_metatags: true
  collect_events: false   # the browser's log
  create_event_when_done: true
  control:
    write_timeout: 30
api:
  port: 8080
  write_timeout: 60
  websocket:
    write_timeout: 5
events:
  write_timeout: 30
# Provide 1+ entries
vdi:
  # chrome | chromium | firefox
  - type: chrome
    # the browser's container
    host: crowler-vdi-1
    port: 4444
    name: crowler-vdi-1
    proxy_url: ""
    # Optional: a proxy

images:
  enabled: false
plugins:
  # Plugins repository location(s)
  locations:
    - type: local
      # Directory or specific files/globs
      path:
        - "./plugins/"
"""

HASH = "argon2id$c2FsdHNhbHQ$aGFzaGhhc2hoYXNo"


def done(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)


class Rooted(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        (self.root / "config").mkdir()
        p = mock.patch.object(_lifecycle, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict("os.environ", {}, clear=False)
        p.start()
        self.addCleanup(p.stop)
        for key in ("CROWLER_POSTGRES_PASSWORD", "CROWLER_DB_PASSWORD", "CROWLER_HMAC_SECRET",
                    "CROWLER_SRC_SHA", "CROWLER_CONFIG_SHA", "CROWLER_BROWSERS", "CROWLER_IMAGE_DAYS",
                    "AMASS_NAMESPACE"):
            _crowler.os.environ.pop(key, None)

    def env(self):
        path = self.root / ".env"
        return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line) \
            if path.exists() else {}


class Configuration(unittest.TestCase):
    HOSTS = ["amass-crowler-vdi-1", "amass-crowler-vdi-2", "amass-crowler-vdi-3"]

    def test_changes_only_the_named_settings(self):
        out = _crowler.configuration(BASE, self.HOSTS).split("\n")
        # the further browsers' entries are added lines, after the first
        # entry's last setting and before what follows the section
        more = []
        for n in (2, 3):
            more += ["  - type: chrome", f"    host: amass-crowler-vdi-{n}", "    port: 4444",
                     f"    name: crowler-vdi-{n}", '    proxy_url: ""']
        at = out.index('    proxy_url: ""') + 1
        self.assertEqual(out[at:at + len(more)], more)
        self.assertEqual(out[at + len(more):at + len(more) + 4],
                         ["    # Optional: a proxy", "", "images:", "  enabled: false"])
        # the rest stays in place
        out = out[:at] + out[at + len(more):]
        self.assertEqual(len(out), len(BASE.split("\n")))
        changed = [(a, b) for a, b in zip(BASE.split("\n"), out) if a != b]
        self.assertEqual(changed, [
            # the start page of a site, and no other page of it
            ("  source_screenshot: false", "  source_screenshot: true"),
            ("  max_depth: 3", "  max_depth: 5"),
            ("  max_links: 100", "  max_links: 0"),
            ("  max_sources: 1", "  max_sources: 3"),
            ("  request_images: true", "  request_images: false"),
            ("  collect_content: true", "  collect_content: false"),
            ("  collect_keywords: true", "  collect_keywords: false"),
            ("  collect_metatags: true", "  collect_metatags: false"),
            ("  collect_events: false   # the browser's log", "  collect_events: true   # the browser's log"),
            ("  create_event_when_done: true", "  create_event_when_done: false"),
            ("  write_timeout: 60", "  write_timeout: 600"),
            # the first browser is reached by its container's name too
            ("    host: crowler-vdi-1", "    host: amass-crowler-vdi-1"),
            # the plugin files, which a directory's name does not load
            ('        - "./plugins/"', '        - "./plugins/*.js"'),
        ])

    def test_the_plugins_path_names_the_files(self):
        out = _crowler.with_plugins(BASE)
        self.assertIn('        - "./plugins/*.js"\n', out)
        self.assertEqual(_crowler.with_plugins(out), out)
        for spoiled, want in (
                (BASE.replace("plugins:\n", "addons:\n"), "0 times as a top-level section"),
                (BASE.replace('- "./plugins/"', '- "./extensions/"'), "found 0 times")):
            with self.assertRaises(ValueError) as raised:
                _crowler.with_plugins(spoiled)
            self.assertIn(want, str(raised.exception))

    def test_one_browser_is_the_maintainers_entry_at_its_container(self):
        out = _crowler.configuration(BASE, self.HOSTS[:1])
        self.assertEqual(len(out.split("\n")), len(BASE.split("\n")))
        self.assertIn("  max_sources: 1\n", out)
        self.assertEqual(out.count("  - type: chrome"), 1)
        self.assertIn("    host: amass-crowler-vdi-1\n", out)

    def test_refuses_browsers_it_was_not_written_for(self):
        for spoiled, want in (
                (BASE.replace("vdi:\n", "browsers:\n"), "0 times"),
                (BASE.replace("    host: crowler-vdi-1", "    host: localhost"), "does not name"),
                (BASE.replace('    proxy_url: ""', '    proxy_url: ""\n  - type: firefox'), "2 entries")):
            with self.assertRaises(ValueError) as raised:
                _crowler.with_browsers(spoiled, self.HOSTS)
            self.assertIn(want, str(raised.exception))

    def test_refuses_a_configuration_it_was_not_written_for(self):
        for spoiled, want in (
                (BASE.replace("  collect_events: false", "  collect_events: maybe"), "is maybe"),
                (BASE.replace("  collect_events: false   # the browser's log\n", ""), "0 times"),
                (BASE.replace("  port: 8080", "  port: 8080\n  write_timeout: 60"), "2 times")):
            with self.assertRaises(ValueError) as caught:
                _crowler.configuration(spoiled, self.HOSTS)
            self.assertIn(want, str(caught.exception))

    def test_the_pinned_commits_are_whole(self):
        for sha in (_crowler.CROWLER_SHA, _crowler.INTEGRATION_SHA):
            self.assertRegex(sha, r"^[0-9a-f]{40}$")


GO = """package crawler

// LogResponseInfo is a response in the network log.
type LogResponseInfo struct {
	Headers    map[string]string `json:"headers,omitempty"` // The headers.
	StatusCode int               `json:"statusCode"`        // The status code of the response.
	StatusText string            `json:"statusText"`
}

// LogRequestInfo is a request in the network log.
type LogRequestInfo struct {
	StatusCode int `json:"statusCode"` // not a response's
}
"""


class Source(Rooted):
    def test_the_field_of_the_one_struct_is_renamed(self):
        out = _crowler.retag(GO, "LogResponseInfo", "StatusCode", "statusCode", "status")
        changed = [(a, b) for a, b in zip(GO.split("\n"), out.split("\n")) if a != b]
        self.assertEqual(changed, [
            ('\tStatusCode int               `json:"statusCode"`        // The status code of the response.',
             '\tStatusCode int               `json:"status"`        // The status code of the response.')])
        # source already changed is left as it is
        self.assertEqual(_crowler.retag(out, "LogResponseInfo", "StatusCode", "statusCode", "status"), out)
        # an option after the name is kept
        self.assertIn('`json:"all,omitempty"`',
                      _crowler.retag(GO, "LogResponseInfo", "Headers", "headers", "all"))

    def test_source_it_was_not_written_for_is_refused(self):
        for spoiled, want in (
                (GO.replace("type LogResponseInfo struct", "type LogAnswerInfo struct"), "not found"),
                (GO.replace('`json:"statusCode"`        // The', '`json:"code"`        // The'), "read as 'code'"),
                (GO.replace("\tStatusCode int               `json", "\tStatus int               `json"),
                 "found 0 times")):
            with self.assertRaises(ValueError) as raised:
                _crowler.retag(spoiled, "LogResponseInfo", "StatusCode", "statusCode", "status")
            self.assertIn(want, str(raised.exception))

    def test_the_checkout_is_patched_once(self):
        target = _crowler.source_dir() / "pkg" / "crawler" / "types.go"
        target.parent.mkdir(parents=True)
        target.write_text(GO)
        _crowler.patch_source()
        patched = target.read_text()
        self.assertEqual(patched.count('`json:"status"`'), 1)
        self.assertEqual(patched.count('`json:"statusCode"`'), 1)   # the request's is left
        _crowler.patch_source()
        self.assertEqual(target.read_text(), patched)
        # source without the file, or with another struct, stops the start
        target.write_text("package crawler\n")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as said, self.assertRaises(SystemExit):
            _crowler.patch_source()
        self.assertIn("CROWLER_SRC_SHA", said.getvalue())


class Added(Rooted):
    """The rulesets and plugins this stack adds to the CROWler."""

    def test_they_are_copied_into_the_checkout_once(self):
        mine = self.root / "crowler"
        (mine / "rules").mkdir(parents=True)
        (mine / "plugins").mkdir()
        (mine / "rules" / "a-ruleset.json").write_text("{}")
        (mine / "rules" / "notes.txt").write_text("not a ruleset")
        (mine / "plugins" / "a_plugin.js").write_text("// name: a_plugin\n")
        theirs = _crowler.source_dir() / "rules" / "TheirOwn-ruleset.json"
        theirs.parent.mkdir(parents=True)
        theirs.write_text("{\"theirs\": true}")

        _crowler.install_added()
        self.assertEqual((_crowler.source_dir() / "rules" / "a-ruleset.json").read_text(), "{}")
        self.assertEqual((_crowler.source_dir() / "plugins" / "a_plugin.js").read_text(), "// name: a_plugin\n")
        self.assertFalse((_crowler.source_dir() / "rules" / "notes.txt").exists())
        self.assertEqual(theirs.read_text(), "{\"theirs\": true}")
        # unchanged files are not written again, so nothing is rebuilt
        copied = _crowler.source_dir() / "rules" / "a-ruleset.json"
        before = copied.stat().st_mtime_ns
        _crowler.install_added()
        self.assertEqual(copied.stat().st_mtime_ns, before)
        # a changed one is
        (mine / "rules" / "a-ruleset.json").write_text("{\"v\": 2}")
        _crowler.install_added()
        self.assertEqual(copied.read_text(), "{\"v\": 2}")

    def test_every_library_rule_reads_a_version_with_the_plugin(self):
        here = HERE.parent / "crowler"
        plugin = (here / "plugins" / "amass_library_version.js").read_text()
        self.assertTrue(plugin.startswith("// name: amass_library_version\n"))
        self.assertIn("// type: vdi_plugin\n", plugin)
        ruleset = json.loads((here / "rules" / "amass-libraries-ruleset.json").read_text())
        rules = [r for g in ruleset["rule_groups"] for r in g["detection_rules"]]
        self.assertGreaterEqual(len(rules), 4)
        keys = [r["object_name"] for r in rules]
        self.assertEqual(len(keys), len(set(keys)), "a library has two rules")
        self.assertEqual(len({r["rule_name"] for r in rules}), len(rules))
        for r in rules:
            # the key Amass's catalog names the product by: lower case, no spaces
            self.assertRegex(r["object_name"], r"^[a-z][a-z0-9_.-]*$")
            self.assertTrue(r["plugin_calls"], r["rule_name"])
            for call in r["plugin_calls"]:
                self.assertEqual(call["plugin_name"], "amass_library_version")
                args = call["plugin_args"]
                self.assertEqual([a["parameter_name"] for a in args], ["path"])
                # what the plugin accepts as a path: property names and dots
                self.assertRegex(args[0]["parameter_value"], r"^[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*){0,5}$")


class Browsers(Rooted):
    def test_the_count_is_a_setting(self):
        self.assertEqual(_crowler.browsers(), 4)
        self.assertEqual(_crowler.browser_hosts(2), ["amass-crowler-vdi-1", "amass-crowler-vdi-2"])
        (self.root / ".env").write_text("CROWLER_BROWSERS=6\nAMASS_NAMESPACE=lab\n")
        self.assertEqual(_crowler.browsers(), 6)
        # the containers Compose runs for the service, under the project's name
        self.assertEqual(_crowler.browser_hosts(2), ["lab-crowler-vdi-1", "lab-crowler-vdi-2"])

    def test_a_count_out_of_range_is_refused(self):
        for bad in ("0", "9", "two", "-1", "1.5"):
            (self.root / ".env").write_text(f"CROWLER_BROWSERS={bad}\n")
            with mock.patch("sys.stderr", new_callable=io.StringIO) as said, self.assertRaises(SystemExit):
                _crowler.browsers()
            self.assertIn("from 1 to 8", said.getvalue(), bad)

    def test_days_of_screenshots_that_are_no_number_are_refused(self):
        for bad in ("soon", "-1", "1.5", "99999"):
            (self.root / ".env").write_text(f"CROWLER_IMAGE_DAYS={bad}\n")
            with mock.patch("sys.stderr", new_callable=io.StringIO) as said, self.assertRaises(SystemExit):
                _crowler.image_days()
            self.assertIn("CROWLER_IMAGE_DAYS", said.getvalue(), bad)


class Flags(unittest.TestCase):
    def test_up_takes_the_crowler_either_way(self):
        parser = _lifecycle.build_up_parser()
        self.assertIsNone(parser.parse_args([]).crowler)
        self.assertTrue(parser.parse_args(["--crowler"]).crowler)
        self.assertFalse(parser.parse_args(["--no-crowler"]).crowler)


class Toggle(Rooted):
    def test_the_flag_is_recorded_and_kept(self):
        (self.root / ".env").write_text("COMPOSE_PROFILES=ai-local\n")
        self.assertFalse(_crowler.resolve_enabled(None))
        self.assertTrue(_crowler.resolve_enabled(True))
        self.assertEqual(self.env()["COMPOSE_PROFILES"], "ai-local,crowler")
        # a later run without the flag keeps it, once
        self.assertTrue(_crowler.resolve_enabled(None))
        self.assertEqual(self.env()["COMPOSE_PROFILES"], "ai-local,crowler")
        self.assertFalse(_crowler.resolve_enabled(False))
        self.assertEqual(self.env()["COMPOSE_PROFILES"], "ai-local")
        self.assertEqual(self.env()["AMASS_CROWLER"], "false")


class Secrets(Rooted):
    def test_generated_once_and_never_numbers(self):
        with mock.patch("builtins.print") as printed:
            _crowler.ensure_secrets()
        first = self.env()
        self.assertEqual(sorted(first), ["CROWLER_DB_PASSWORD", "CROWLER_HMAC_SECRET", "CROWLER_POSTGRES_PASSWORD"])
        for value in first.values():
            self.assertRegex(value, r"^c[0-9a-f]{64}$")
        self.assertEqual(len(set(first.values())), 3)
        # the names are said, never the values
        said = " ".join(str(a) for call in printed.call_args_list for a in call.args)
        for value in first.values():
            self.assertNotIn(value, said)
        _crowler.ensure_secrets()
        self.assertEqual(self.env(), first)

    def test_a_value_of_the_environment_is_not_replaced(self):
        _crowler.os.environ["CROWLER_HMAC_SECRET"] = "from-the-shell"
        with mock.patch("builtins.print"):
            _crowler.ensure_secrets()
        self.assertNotIn("CROWLER_HMAC_SECRET", self.env())


class Account(Rooted):
    def setUp(self):
        super().setUp()
        src = self.root / "data" / "crowler" / "src"
        src.mkdir(parents=True)
        (src / "Dockerfile.thecrowler").write_text(
            "#FROM golang@sha256:old AS builder\nFROM golang@sha256:abc AS builder\nFROM alpine@sha256:def\n")
        self.calls, self.inputs = [], []
        self.seeded, self.stored = "0", []

        def fake_run(cmd, **kw):
            self.calls.append(cmd)
            self.inputs.append(kw.get("input"))
            if "psql" in cmd:
                return done(self.seeded + "\n" if "SELECT count" in kw.get("input", "") else "")
            if "list" in cmd:
                return done(json.dumps([{"set": "datasources", "source": "crowler", "field": f}
                                        for f in self.stored]))
            if cmd[:2] == ["docker", "run"]:
                return done(HASH + "\n")
            return done()
        p = mock.patch.object(_lifecycle, "run", side_effect=fake_run)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch("builtins.print")
        self.printed = p.start()
        self.addCleanup(p.stop)

    def test_an_account_in_place_is_left_alone(self):
        self.seeded, self.stored = "1", ["username", "password"]
        _crowler.ensure_account(["docker", "compose"], "amass")
        self.assertFalse(any(c[:2] == ["docker", "run"] or "set" in c for c in self.calls))

    def test_a_missing_account_is_made_on_both_sides(self):
        for seeded, stored in (("0", []), ("1", ["username"]), ("0", ["username", "password"])):
            self.calls, self.inputs = [], []
            self.seeded, self.stored = seeded, stored
            _crowler.ensure_account(["docker", "compose"], "amass")

            hashing = [i for i, c in enumerate(self.calls) if c[:2] == ["docker", "run"]]
            self.assertEqual(len(hashing), 1, (seeded, stored))
            run = self.calls[hashing[0]]
            # the CROWler's own Go image and helper, the source read-only
            self.assertIn("golang@sha256:abc", run)
            self.assertIn(f"{self.root / 'data' / 'crowler' / 'src'}:/src:ro", run)
            password = self.inputs[hashing[0]].strip()
            self.assertGreaterEqual(len(password), 32)

            written = [i for i in self.inputs if i and "INSERT INTO Users" in i]
            self.assertEqual(len(written), 1)
            self.assertIn(HASH, written[0])
            self.assertIn("r.name = 'admin'", written[0])
            # the password itself reaches the hash and the store, nothing else
            self.assertNotIn(password, written[0])
            sets = [(c[-2:], i) for c, i in zip(self.calls, self.inputs) if "set" in c]
            self.assertEqual(sets, [(["CROWler", "username"], "amass\n"), (["CROWler", "password"], password + "\n")])
            said = " ".join(str(a) for call in self.printed.call_args_list for a in call.args)
            self.assertNotIn(password, said)
            self.assertNotIn(HASH, said)
            for cmd in self.calls:
                self.assertNotIn(password, " ".join(cmd))

    def test_a_hash_of_another_shape_is_refused(self):
        with mock.patch.object(_lifecycle, "run", return_value=done("'); DROP TABLE Users; --\n")):
            with self.assertRaises(SystemExit):
                _crowler.hash_password("secret-for-the-test", "amass")


class Configured(Rooted):
    def setUp(self):
        super().setUp()
        self.config = self.root / "config" / "config.yaml"
        p = mock.patch("builtins.print")
        self.printed = p.start()
        self.addCleanup(p.stop)

    def said(self):
        return " ".join(str(a) for call in self.printed.call_args_list for a in call.args)

    def test_knows_whether_the_configuration_names_the_crowler(self):
        self.config.write_text("options:\n  # crowler:\n  #   url: \"http://crowler-api:8080\"\n")
        self.assertFalse(_crowler.configured())
        self.config.write_text("options:\n  crowler:   # the heavier crawler\n    url: \"http://crowler-api:8080\"\n")
        self.assertTrue(_crowler.configured())

    def test_adds_the_section_and_nothing_else(self):
        before = ("scope:\n  domains:\n    - example.com\noptions:   # how a run behaves\n"
                  "    # crowler:\n    #   url: \"http://crowler-api:8080\"\n"
                  "    active: true\n    engine: \"http://engine:4000\"\ntransformations: {}\n")
        self.config.write_text(before)
        _crowler.configure()
        after = self.config.read_text()
        self.assertTrue(_crowler.configured())
        # the new lines sit under options, indented as the options there are
        added = [line for line in after.split("\n") if line not in before.split("\n")]
        self.assertEqual(added[2:], ["    crowler:", '        url: "http://crowler-api:8080"',
                                     "        allow_http: true", "        wait: 25m",
                                     "        images: /crowler-images"])
        self.assertTrue(all(line.startswith("    # ") for line in added[:2]))
        at = after.split("\n").index("    crowler:")
        self.assertEqual(after.split("\n")[at - 3], "options:   # how a run behaves")
        # every line that was there is still there, in its order
        kept = [line for line in after.split("\n") if line not in added]
        self.assertEqual(kept, before.split("\n"))
        # a second start changes nothing
        _crowler.configure()
        self.assertEqual(self.config.read_text(), after)
        self.assertIn("left as it is", self.said())

    def test_the_section_it_added_earlier_is_tuned(self):
        # as an earlier version of the script added it, with one setting the
        # user has since chosen
        head = ("options:\n  # The CROWler beside this stack, the heavier web crawler. Added by\n"
                "  # ./scripts/up --crowler; remove these lines to stop using it.\n"
                "  crowler:\n    url: \"http://crowler-api:8080\"\n    allow_http: true\n")
        shots = "    images: /crowler-images\n"
        for was, now in (
                # what earlier versions wrote is taken back
                ("    sites: 1\n    wait: 45m\n", "    wait: 25m\n" + shots),
                ("", "    wait: 25m\n" + shots),
                # a section written before the CROWler's screenshots were read
                ("    wait: 25m\n", "    wait: 25m\n" + shots),
                # what the user has chosen since is kept
                ("    sites: 1\n    wait: 2h\n", "    wait: 2h\n" + shots),
                ("    sites: 4\n    wait: 45m\n", "    sites: 4\n    wait: 25m\n" + shots),
                ("    wait: 25m\n    images: /mnt/shots\n", "    wait: 25m\n    images: /mnt/shots\n")):
            self.config.write_text(head + was + "  active: true\n")
            _crowler.configure()
            self.assertEqual(self.config.read_text(), head + now + "  active: true\n", was)
            if was != now:
                self.assertIn("brought up to date", self.said())
        # and then left as it is
        after = self.config.read_text()
        _crowler.configure()
        self.assertEqual(self.config.read_text(), after)

    def test_a_section_of_the_users_own_is_left_alone(self):
        own = "options:\n  crowler:\n    url: \"https://crowler.example.com\"\n"
        self.config.write_text(own)
        _crowler.configure()
        self.assertEqual(self.config.read_text(), own)

    def test_options_that_are_missing_or_empty(self):
        self.config.write_text("scope:\n  domains:\n    - example.com\n")
        _crowler.configure()
        self.assertTrue(self.config.read_text().endswith(
            'options:\n  # The CROWler beside this stack, the heavier web crawler. Added by\n'
            '  # ./scripts/up --crowler; remove these lines to stop using it.\n'
            '  crowler:\n    url: "http://crowler-api:8080"\n    allow_http: true\n    wait: 25m\n'
            '    images: /crowler-images\n'))
        self.assertTrue(self.config.read_text().startswith("scope:\n  domains:\n    - example.com\n\noptions:\n"))

        self.config.write_text("options:\nscope:\n  domains: []\n")
        _crowler.configure()
        self.assertIn('options:\n  # The CROWler', self.config.read_text())
        self.assertTrue(self.config.read_text().endswith(
            "    wait: 25m\n    images: /crowler-images\nscope:\n  domains: []\n"))

    def test_old_screenshots_are_removed_at_a_start(self):
        done = mock.Mock(returncode=0, stderr="")
        with mock.patch.object(_lifecycle, "run", return_value=done) as run:
            self.assertEqual(_crowler.image_days(), 30)
            _crowler.prune_images(["docker", "compose"], _crowler.image_days())
        cmd = run.call_args.args[0]
        # in the CROWler's engine container, which owns the images
        self.assertEqual(cmd[:5], ["docker", "compose", "exec", "-T", "crowler-engine"])
        # only screenshots, only in the images folder itself, 30 days old or more
        self.assertEqual(cmd[5:], ["find", "/app/data/images", "-maxdepth", "1", "-type", "f", "-name", "s*-*.png",
                                   "-mtime", "+29", "-delete"])
        self.assertEqual(self.said(), "")

        # another number of days, from .env
        (self.root / ".env").write_text("CROWLER_IMAGE_DAYS=7\n")
        self.assertEqual(_crowler.prune_command(_crowler.image_days())[-3:], ["-mtime", "+6", "-delete"])

    def test_screenshots_are_all_kept_with_zero_days(self):
        (self.root / ".env").write_text("CROWLER_IMAGE_DAYS=0\n")
        with mock.patch.object(_lifecycle, "run") as run:
            _crowler.prune_images(["docker", "compose"], _crowler.image_days())
        run.assert_not_called()

    def test_a_start_does_not_fail_over_the_screenshots(self):
        done = mock.Mock(returncode=1, stderr="warning\nfind: /app/data/images: Permission denied\n")
        with mock.patch.object(_lifecycle, "run", return_value=done):
            _crowler.prune_images(["docker", "compose"], 30)
        self.assertIn("could not be removed: find: /app/data/images: Permission denied", self.said())

    def test_options_on_one_line_are_not_rewritten(self):
        one_line = "options: {active: true}\n"
        self.config.write_text(one_line)
        _crowler.configure()
        self.assertEqual(self.config.read_text(), one_line)
        self.assertIn("could not be given a crowler section", self.said())
        self.assertIn('url: "http://crowler-api:8080"', self.said())


if __name__ == "__main__":
    unittest.main()
