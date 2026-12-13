#!/usr/bin/env bash
# Fail, never skip, when the core credential is absent: a skip reports Success.
set -euo pipefail

if [ -z "${CORE_TOKEN:-}" ]; then
  echo "::error title=CORE_TOKEN missing::The private core cannot be installed: the CORE_TOKEN secret is not set in this repository, or this run comes from a fork or Dependabot pull request, which GitHub gives no Actions secrets. This is not a failure of the code; run the local check in AGENTS.md (Verify)."
  exit 1
fi
echo "CORE_TOKEN is present (value not shown)."
