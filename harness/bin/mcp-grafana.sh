#!/usr/bin/env bash
set -euo pipefail

export PATH="/root/.local/share/mise/shims:/root/.local/bin:${PATH}"
export SSL_CERT_FILE="${SSL_CERT_FILE:-/etc/ssl/certs/ca-certificates.crt}"
export REQUESTS_CA_BUNDLE="${REQUESTS_CA_BUNDLE:-/etc/ssl/certs/ca-certificates.crt}"
export UV_NATIVE_TLS="${UV_NATIVE_TLS:-true}"

if [[ -z "${GRAFANA_URL:-}" ]]; then
    echo "ERROR: GRAFANA_URL is not set; cannot start read-only grafana MCP server." >&2
    exit 1
fi
if [[ -z "${GRAFANA_SERVICE_ACCOUNT_TOKEN:-}" ]]; then
    echo "ERROR: GRAFANA_SERVICE_ACCOUNT_TOKEN is not set; cannot start read-only grafana MCP server." >&2
    exit 1
fi

exec uvx mcp-grafana --disable-write "$@"
