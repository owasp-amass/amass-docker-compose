# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0
"""The Asset Database's query statistics: pg_stat_statements, which the
assetdb service loads at start, is created in the database once, as the
superuser, so `amass db query-stats` can name the queries that take the most
time. A database made before it was added gets it here; a new one gets it
from asset-db's first-start script."""
from __future__ import annotations

import subprocess

# created as the superuser in the database Amass uses, and readable by
# Amass's own user (pg_read_all_stats only reads statistics)
QUERY_STATS_SQL = ('CREATE EXTENSION IF NOT EXISTS pg_stat_statements WITH SCHEMA public; '
                   'GRANT pg_read_all_stats TO "$AMASS_USER";')


def query_stats_command(base: list[str]) -> list[str]:
    """The command that creates the extension inside the assetdb service,
    with the service's own settings, so no password leaves it."""
    return base + ["exec", "-T", "assetdb", "sh", "-c",
                   'psql -v ON_ERROR_STOP=1 -q -U postgres -d "$AMASS_DB" -c "' +
                   QUERY_STATS_SQL.replace('"', '\\"') + '"']


def enable_query_stats(base: list[str], run) -> bool:
    """Creates the extension; a failure is told and the start goes on, since
    only the statistics are missing then."""
    proc = run(query_stats_command(base), capture_output=True, text=True)
    if proc.returncode:
        print("Note: the Asset Database's query statistics are off "
              "(pg_stat_statements could not be created): " + (proc.stderr or "").strip())
        return False
    return True
