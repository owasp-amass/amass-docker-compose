# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""Tests of the amass wrapper (scripts/amass.py): python3 -m unittest scripts/test_amass.py"""
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("amass_wrapper", HERE / "amass.py")
amass = importlib.util.module_from_spec(spec)
spec.loader.exec_module(amass)


def done(stdout="", code=0):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.answers = {}

        def fake_run(cmd, **kw):
            self.calls.append(cmd)
            for key, value in self.answers.items():
                if key in " ".join(cmd):
                    return value
            return done()
        patcher = mock.patch.object(amass.subprocess, "run", side_effect=fake_run)
        patcher.start()
        self.addCleanup(patcher.stop)
        which = mock.patch.object(amass.shutil, "which", side_effect=lambda n: "/usr/bin/" + n if n == "docker" else None)
        which.start()
        self.addCleanup(which.stop)

    def test_subcommands_run_their_service(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=True):
            amass.main(["lens", "attack-paths", "-d", "example.com"])
        self.assertEqual(self.calls[-1], ["docker", "compose", "run", "--rm", "lens", "attack-paths", "-d",
                                          "example.com"])

    def test_piped_input_reaches_the_container(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=False):
            amass.main(["secrets", "set", "Shodan", "apikey"])
        self.assertIn("-T", self.calls[-1])

    def test_amass_itself_answers_the_rest(self):
        with mock.patch.object(sys.stdin, "isatty", return_value=False):
            amass.main(["-version"])
        self.assertEqual(self.calls[-1][-3:], ["/bin/amass", "lens", "-version"])
        self.assertIn("--no-deps", self.calls[-1])
        self.assertIn("-T", self.calls[-1])

    def test_a_terminal_keeps_the_colours(self):
        # at a terminal the container gets one too, so amass draws its colours
        with mock.patch.object(sys.stdin, "isatty", return_value=True), \
                mock.patch.object(sys.stdout, "isatty", return_value=True):
            amass.main(["-h"])
        self.assertNotIn("-T", self.calls[-1])

    def test_engine_is_left_to_the_stack(self):
        with mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(amass.main(["engine"]), 1)
        self.assertEqual(self.calls, [])

    def test_completion_asks_a_running_container_first(self):
        self.answers = {"ps --status running": done("mcp\nassetdb\n"),
                        "exec -T mcp /bin/amass __complete": done("lens\tRead-only views\n")}
        out = io.StringIO()
        with mock.patch("sys.stdout", new=out):
            amass.main(["__complete", "le"])
        self.assertEqual(out.getvalue(), "lens\tRead-only views\n")
        self.assertFalse(any("run" in c for c in self.calls[1:]))

    def test_completion_starts_a_container_when_none_runs(self):
        self.answers = {"ps --status running": done("assetdb\n"),
                        "__complete": done("lens\tRead-only views\n")}
        out = io.StringIO()
        with mock.patch("sys.stdout", new=out):
            amass.main(["__complete", "le"])
        self.assertEqual(out.getvalue(), "lens\tRead-only views\n")
        self.assertIn("--entrypoint", self.calls[-1])

    def test_shells(self):
        self.assertEqual(amass.shell_of("/bin/zsh"), "zsh")
        self.assertEqual(amass.shell_of("C:/Program Files/PowerShell/7/pwsh.exe"), "powershell")
        self.assertEqual(amass.shell_of("/bin/tcsh"), "")


class Install(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        which = mock.patch.object(amass.shutil, "which", return_value=None)
        which.start()
        self.addCleanup(which.stop)
        env = mock.patch.dict(amass.os.environ, {"XDG_CONFIG_HOME": str(self.home / ".config")})
        env.start()
        self.addCleanup(env.stop)

    def test_each_shell_once(self):
        (self.home / ".zshrc").write_text("export EDITOR=vi")
        profile = self.home / "Documents" / "PowerShell" / "profile.ps1"
        for shell in amass.SHELLS:
            amass.install(shell, self.home, "SCRIPT " + shell, profiles=lambda: [str(profile)])
            again = amass.install(shell, self.home, "SCRIPT " + shell, profiles=lambda: [str(profile)])
            if shell != "fish":
                self.assertIn("already loads it", again[-1])
        zshrc = (self.home / ".zshrc").read_text()
        self.assertTrue(zshrc.startswith("export EDITOR=vi\n"))
        self.assertEqual(zshrc.count(amass.BEGIN), 1)
        self.assertEqual(zshrc.count(amass.END), 1)
        self.assertIn(str(amass.BIN), zshrc)
        self.assertIn("compinit", zshrc)
        self.assertIn(". \"", (self.home / ".bashrc").read_text())
        self.assertIn("Test-Path", profile.read_text())
        self.assertEqual((self.home / ".config" / "fish" / "completions" / "amass.fish").read_text(), "SCRIPT fish")
        self.assertIn("fish_add_path", (self.home / ".config" / "fish" / "conf.d" / "amass.fish").read_text())

    def test_replaces_the_block_another_install_wrote(self):
        # the earlier single-line block amass's own install wrote, between the
        # user's own lines
        rc = self.home / ".zshrc"
        rc.write_text("export EDITOR=vi\n\n# amass shell completion\n"
                      "(( $+functions[compdef] )) || { autoload -Uz compinit && compinit }; "
                      "command -v amass >/dev/null && source <(amass completion zsh)\nalias ll='ls -l'\n")
        out = amass.install("zsh", self.home, "SCRIPT")
        self.assertIn("Updated", out[-1])
        text = rc.read_text()
        self.assertNotIn("source <(amass completion zsh)", text)
        self.assertIn(str(amass.BIN), text)
        self.assertTrue(text.startswith("export EDITOR=vi\n"))
        self.assertTrue(text.endswith("alias ll='ls -l'\n"))
        self.assertEqual(text.count(amass.BEGIN), 1)
        # and a block between the markers is replaced in place too
        rc.write_text("a\n" + amass.BEGIN + "\nSTALE-COMPLETION-LINE\n" + amass.END + "\nb\n")
        amass.install("zsh", self.home, "SCRIPT")
        text = rc.read_text()
        self.assertTrue(text.startswith("a\n" + amass.BEGIN) and text.endswith(amass.END + "\nb\n"))
        self.assertNotIn("STALE-COMPLETION-LINE", text)

    def test_no_powershell_says_what_to_add(self):
        with self.assertRaises(SystemExit) as caught:
            amass.install("powershell", self.home, "SCRIPT", profiles=lambda: [])
        self.assertIn("$PROFILE", str(caught.exception))

    def test_windows_paths_for_git_bash(self):
        with mock.patch.object(amass.platform, "system", return_value="Windows"):
            self.assertEqual(amass.posix_path("C:\\Users\\jeff\\amass\\bin"), "/c/Users/jeff/amass/bin")
        self.assertEqual(amass.posix_path("/home/jeff/bin"), "/home/jeff/bin")


if __name__ == "__main__":
    unittest.main()
