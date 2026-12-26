#!/usr/bin/env bash
# Copyright © by Jeff Foley 2017-2026. All rights reserved.
# Use of this source code is governed by Apache 2 LICENSE that can be found in the LICENSE file.
# SPDX-License-Identifier: Apache-2.0

# Read-only, non-network smoke test after the isolated PostgreSQL and
# engine services have been explicitly started by the operator.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
declare -a files=(-f compose.yaml)
python3 scripts/check-ai-compose.py
docker compose "${files[@]}" exec -T assetdb pg_isready -U postgres -d postgres
docker compose "${files[@]}" exec -T engine /bin/ae_isready --host 127.0.0.1
# The .invalid TLD is reserved; this checks indexed PostgreSQL lookup only,
# never performs DNS resolution, collection, or inference.
if result="$(docker compose "${files[@]}" run --rm --no-deps lens \
  paths -d amass-preflight-only.invalid -to Organization 2>&1)"; then
  echo "reserved smoke-test FQDN unexpectedly exists in this database" >&2
  exit 1
fi
if [[ "$result" != *"is not a stored domain name"* ]]; then
  echo "unexpected indexed lookup result: $result" >&2
  exit 1
fi
echo "PASS: OAM indexed asset lookup works against isolated PostgreSQL"
echo "PASS: engine API ready; no AI inference or Internet collection occurred"
