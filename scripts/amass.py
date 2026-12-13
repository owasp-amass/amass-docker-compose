#!/usr/bin/env python3
# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""amass: the Amass command line, run in this Compose project's services.

Type `amass lens attack -d example.com` from any directory and it runs
`docker compose run --rm lens attack -d example.com` here. Commands and
flags complete with Tab once `amass completion install` has set up the shell
(bash, zsh, fish or PowerShell), on Linux, macOS and Windows.

The launchers are bin/amass (Linux and macOS, any shell) and bin/amass.cmd
(Windows, in cmd and PowerShell, whatever the script execution policy);
`amass completion install` also puts bin/ on PATH.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin"

# The subcommands that have a Compose service of their own, run with that
# service's configuration, volumes and network.
SERVICES = {"ai": "ai", "lens": "lens", "review": "review", "db": "db", "export": "export", "secrets": "secrets",
            "vuln-update": "vuln-update", "enum": "enum", "assoc": "assoc", "viz": "viz"}
# What runs amass itself (its usage, version and completion) uses this
# service's image, without starting the database.
TOOL_SERVICE = "lens"
# Running services whose image has amass, asked first for completions: a
# running container answers far faster than a new one.
COMPLETION_SERVICES = ["mcp", "engine"]
SHELLS = ["bash", "zsh", "fish", "powershell"]
# The block install writes in a profile, between these lines; amass's own
# completion install writes the same block, so whichever runs last replaces
# it. LEGACY began the earlier, single-line block.
BEGIN = "# >>> amass shell completion >>>"
END = "# <<< amass shell completion <<<"
LEGACY = "# amass shell completion"


def compose(*args: str, capture: bool = False) -> subprocess.CompletedProcess:
    """Run docker compose in this project's directory, which reads its .env."""
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=capture,
                          text=True if capture else None)


def tty_flags() -> list[str]:
    # without a terminal on standard input (a pipe, a redirected file), the
    # container gets none either, so the input reaches it
    return [] if sys.stdin.isatty() else ["-T"]


def run_service(service: str, args: list[str]) -> int:
    return compose("run", "--rm", *tty_flags(), service, *args).returncode


def run_amass(args: list[str], capture: bool = False) -> subprocess.CompletedProcess:
    # a terminal for the container when the user is at one, so amass draws
    # its colours (the logo, its messages); none when its output is read
    # here (completion) or goes to a pipe
    interactive = not capture and sys.stdin.isatty() and sys.stdout.isatty()
    tty = [] if interactive else ["-T"]
    return compose("run", "--rm", "--no-deps", *tty, "--entrypoint", "/bin/amass", TOOL_SERVICE, *args,
                   capture=capture)


def running_services() -> set[str]:
    proc = compose("ps", "--status", "running", "--services", capture=True)
    return set(proc.stdout.split()) if proc.returncode == 0 else set()


def complete(words: list[str]) -> int:
    """Answer the completion scripts: amass __complete, asked of a running
    container when there is one, else of a new one."""
    running = running_services()
    for service in COMPLETION_SERVICES:
        if service in running:
            proc = compose("exec", "-T", service, "/bin/amass", "__complete", *words, capture=True)
            if proc.returncode == 0:
                sys.stdout.write(proc.stdout)
                return 0
    proc = run_amass(["__complete", *words], capture=True)
    sys.stdout.write(proc.stdout if proc.returncode == 0 else "")
    return 0


def shell_of(value: str) -> str:
    name = Path(value).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    if name == "pwsh":
        return "powershell"
    return name if name in SHELLS else ""


def default_shell() -> str:
    shell = shell_of(os.environ.get("SHELL", ""))
    if not shell and platform.system() == "Windows":
        shell = "powershell"
    return shell


def write_block(path: Path, lines: list[str]) -> str:
    """Put the completion's block in a profile, in place of the one there
    (written by this or by amass's own completion install) or at its end.
    Returns "added", "updated" or "unchanged"."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    block = BEGIN + "\n" + "\n".join(lines) + "\n" + END + "\n"
    rows = text.splitlines(keepends=True)
    start = end = None
    for i, row in enumerate(rows):
        if row.strip() == BEGIN and start is None:
            start = i
        elif row.strip() == END and start is not None:
            end = i + 1
            break
        elif row.strip() == LEGACY and start is None:
            # the earlier block: the marker and the lines after it that load
            # the completion
            start, end = i, i + 1
            while end < len(rows) and ("amass" in rows[end] or "compinit" in rows[end]):
                end += 1
            break
    if start is not None and end is not None:
        if "".join(rows[start:end]) == block:
            return "unchanged"
        rows[start:end] = [block]
        status = "updated"
    else:
        if text and not text.endswith("\n"):
            rows.append("\n")
        rows.append(("\n" if text else "") + block)
        status = "added"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(rows), encoding="utf-8")
    return status


def powershell_profiles() -> list[str]:
    """The profiles of the PowerShells installed, each asked where it is."""
    out = []
    for exe in ("pwsh", "powershell"):
        path = shutil.which(exe)
        if not path:
            continue
        proc = subprocess.run([path, "-NoProfile", "-NonInteractive", "-Command",
                               "$PROFILE.CurrentUserCurrentHost"], capture_output=True, text=True)
        profile = proc.stdout.strip()
        if proc.returncode == 0 and profile and profile not in out:
            out.append(profile)
    return out


def posix_path(path: str) -> str:
    """A Windows path as bash and zsh on Windows (Git Bash, MSYS) write it:
    C:\\Users\\x becomes /c/Users/x. Other paths are left as they are."""
    if platform.system() != "Windows" or len(path) < 2 or path[1] != ":":
        return path
    return "/" + path[0].lower() + path[2:].replace("\\", "/")


def config_dir(home: Path) -> Path:
    if platform.system() == "Windows":
        return Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "amass"
    return Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "amass"


def install(shell: str, home: Path, script: str, profiles=powershell_profiles) -> list[str]:
    """Set a shell up: save the completion script, and add to its profile a
    line that loads it and one that puts bin/ on PATH. Running it again
    changes nothing. Returns what it did."""
    done = []
    on_path = shutil.which("amass") is not None and Path(shutil.which("amass")).resolve().parent == BIN.resolve()
    bin_dir = str(BIN)
    if shell == "fish":
        target = home / ".config" / "fish" / "completions" / "amass.fish"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(script, encoding="utf-8")
        done.append(f"Saved the fish completion to {target}.")
        if not on_path:
            conf = home / ".config" / "fish" / "conf.d" / "amass.fish"
            conf.parent.mkdir(parents=True, exist_ok=True)
            conf.write_text(f"{BEGIN}\nfish_add_path --path '{bin_dir}'\n{END}\n", encoding="utf-8")
            done.append(f"Put {bin_dir} on PATH in {conf}.")
        return done

    saved = config_dir(home) / ("completion.ps1" if shell == "powershell" else f"completion.{shell}")
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(script, encoding="utf-8")
    done.append(f"Saved the {shell} completion to {saved}.")

    if shell in ("zsh", "bash"):
        rc = home / (".zshrc" if shell == "zsh" else ".bashrc")
        bin_dir, saved_path = posix_path(bin_dir), posix_path(str(saved))
        lines = [f'case ":$PATH:" in *":{bin_dir}:"*) ;; *) export PATH="{bin_dir}:$PATH" ;; esac']
        if shell == "zsh":
            lines.append("(( $+functions[compdef] )) || { autoload -Uz compinit && compinit }")
        lines.append(f'[ -f "{saved_path}" ] && . "{saved_path}"')
        status = write_block(rc, lines)
        if status == "unchanged":
            done.append(f"{rc} already loads it.")
        else:
            done.append(f"{status.capitalize()} the completion and {bin_dir} on PATH in {rc}; open a new "
                        f"{shell}, or run: source {rc}")
        return done

    if shell == "powershell":
        found = profiles()
        if not found:
            raise SystemExit("No PowerShell (pwsh or powershell) was found to ask for its profile. Add these "
                             f"lines to your profile ($PROFILE):\n  $env:Path = '{bin_dir};' + $env:Path\n"
                             f"  . '{saved}'")
        lines = [f"if (($env:Path -split [IO.Path]::PathSeparator) -notcontains '{bin_dir}') "
                 f"{{ $env:Path = '{bin_dir}' + [IO.Path]::PathSeparator + $env:Path }}",
                 f"if (Test-Path '{saved}') {{ . '{saved}' }}"]
        for profile in found:
            status = write_block(Path(profile), lines)
            if status == "unchanged":
                done.append(f"{profile} already loads it.")
            else:
                done.append(f"{status.capitalize()} the completion and {bin_dir} on PATH in {profile}; open a "
                            "new PowerShell, or run: . $PROFILE")
        return done
    raise SystemExit(f"no completion for the {shell!r} shell; name one of {', '.join(SHELLS)}")


def completion(args: list[str]) -> int:
    if args and args[0] == "install":
        shell = args[1] if len(args) > 1 else default_shell()
        if shell not in SHELLS:
            print(f"name the shell: amass completion install <{'|'.join(SHELLS)}>", file=sys.stderr)
            return 1
        proc = run_amass(["completion", shell], capture=True)
        if proc.returncode != 0 or not proc.stdout.strip():
            print("The Amass image gives no completion script; rebuild it (scripts/up) and try again.\n" +
                  (proc.stderr or ""), file=sys.stderr)
            return 1
        for line in install(shell, Path.home(), proc.stdout):
            print(line)
        return 0
    proc = run_amass(["completion", *args], capture=True)
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr or "")
    return proc.returncode


def main(argv: list[str]) -> int:
    if not shutil.which("docker"):
        print("amass: docker is not on PATH; this command runs Amass in Docker Compose", file=sys.stderr)
        return 1
    if not argv:
        return run_amass([]).returncode
    sub, rest = argv[0], argv[1:]
    if sub == "__complete":
        return complete(rest)
    if sub == "completion":
        return completion(rest)
    if sub == "engine":
        print("amass: the engine runs as a Compose service; start the stack with scripts/up", file=sys.stderr)
        return 1
    if sub in SERVICES:
        return run_service(SERVICES[sub], rest)
    # the usage, the version and anything else amass answers itself
    return run_amass(argv).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
