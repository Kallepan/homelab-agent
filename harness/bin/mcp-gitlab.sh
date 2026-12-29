#!/usr/bin/env bash
set -euo pipefail

export PATH="/root/.local/share/mise/shims:/root/.local/bin:${PATH}"
export SSL_CERT_FILE="${SSL_CERT_FILE:-/etc/ssl/certs/ca-certificates.crt}"
export NODE_EXTRA_CA_CERTS="${NODE_EXTRA_CA_CERTS:-/etc/ssl/certs/ca-certificates.crt}"

export GITLAB_PERSONAL_ACCESS_TOKEN="${GITLAB_PERSONAL_ACCESS_TOKEN:-${GITLAB_TOKEN:-}}"
export GITLAB_API_URL="${GITLAB_API_URL:-https://${GITLAB_HOST:-gitlab.com}/api/v4}"

if [[ -z "${GITLAB_PERSONAL_ACCESS_TOKEN}" ]]; then
    echo "ERROR: GITLAB_TOKEN (or GITLAB_PERSONAL_ACCESS_TOKEN) is not set; cannot start gitlab MCP server." >&2
    exit 1
fi

exec npx -y @zereight/mcp-gitlab "$@"
