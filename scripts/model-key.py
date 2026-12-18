#!/usr/bin/env python3
# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0

r"""Store a model's API key once, encrypted in the Asset Database.

Run it with the scripts/ wrappers (``./scripts/model-key`` on macOS/Linux,
``scripts\model-key.cmd`` or ``.\scripts\model-key.ps1`` on Windows) or
directly: ``python3 scripts/model-key.py [VARIABLE] [--from-env]``.

The engine, the MCP server, the provider health checker and ``amass ai`` read
a model key from the store when the variable it stands for, such as
ANTHROPIC_API_KEY, is not exported in the shell that starts them. An exported
variable always wins. The key is typed at a prompt that does not echo it, or
taken from the variable with --from-env, and handed to the secrets service on
its standard input: it is never written to a file or shown.

  model-key                     the key of the first variable the stack needs
  model-key ANTHROPIC_API_KEY   the key of this variable
  model-key --from-env          store the value exported in this shell
  model-key --delete VARIABLE   remove a stored key
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lifecycle import (  # noqa: E402
    MODEL_KEY_SET, VARIABLE_NAME, check_prerequisites, compose_base, ensure_secrets_key, fail,
    model_key_variables, run)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        prog="model-key",
        description="Store a model's API key once, encrypted in the Asset Database, for the "
                    "services the variable is not exported to.")
    parser.add_argument("variable", nargs="?",
                        help="the variable the key stands for (default: the first the stack needs)")
    parser.add_argument("--from-env", action="store_true",
                        help="store the value exported in this shell, without a prompt")
    parser.add_argument("--delete", action="store_true", help="remove the stored key")
    args = parser.parse_args(argv)

    variable = args.variable
    if not variable:
        needed = model_key_variables()
        if not needed:
            fail("the configuration names no model key; give the variable, such as ANTHROPIC_API_KEY")
        variable = needed[0]
    if not VARIABLE_NAME.match(variable):
        fail(f"{variable!r} is not an environment variable's name (capital letters, digits and '_')")

    check_prerequisites()
    ensure_secrets_key()
    base = compose_base(False)

    if args.delete:
        run(base + ["run", "--rm", "-T", "secrets", "delete", "-set", MODEL_KEY_SET, variable], check=True)
        return

    if args.from_env:
        value = os.environ.get(variable, "").strip()
        if not value:
            fail(f"{variable} is not exported in this shell")
    else:
        value = getpass.getpass(f"{variable} (not shown): ").strip()
        if not value:
            fail("no key was given")

    proc = run(base + ["run", "--rm", "-T", "secrets", "model-key", variable], input=value + "\n", text=True)
    if proc.returncode:
        sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
