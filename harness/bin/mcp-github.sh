#!/usr/bin/env bash
set -euo pipefail

export PATH="/root/.local/share/mise/shims:/root/.local/bin:${PATH}"
export SSL_CERT_FILE="${SSL_CERT_FILE:-/etc/ssl/certs/ca-certificates.crt}"

export GITHUB_PERSONAL_ACCESS_TOKEN="${GITHUB_PERSONAL_ACCESS_TOKEN:-${GITHUB_TOKEN:-}}"

if [[ -z "${GITHUB_PERSONAL_ACCESS_TOKEN}" ]]; then
    echo "ERROR: GITHUB_TOKEN (or GITHUB_PERSONAL_ACCESS_TOKEN) is not set; cannot start github MCP server." >&2
    exit 1
fi

exec github-mcp-server stdio "$@"
