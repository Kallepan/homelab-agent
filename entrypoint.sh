#!/usr/bin/env bash
set -euo pipefail

CONFIG_DIR="${HOME}/.gemini/antigravity-cli"
SETTINGS_FILE="${CONFIG_DIR}/settings.json"

mkdir -p "${CONFIG_DIR}"

# Import custom CA certificates mounted read-only at /config/certs into the system trust store
if [[ -d /config/certs ]]; then
    shopt -s nullglob
    CA_UPDATED=0
    for src in /config/certs/*.crt /config/certs/*.pem; do
        [[ -f "${src}" ]] || continue
        base="$(basename "${src}")"
        dest_name="${base%.*}.crt"
        cp -f "${src}" "/usr/local/share/ca-certificates/${dest_name}"
        chmod 644 "/usr/local/share/ca-certificates/${dest_name}"
        CA_UPDATED=1
    done
    shopt -u nullglob
    if [[ "${CA_UPDATED}" -eq 1 ]]; then
        update-ca-certificates >/dev/null 2>&1 || update-ca-certificates
    fi
fi

# Seed or non-destructively merge default settings while preserving user customizations
if [[ -f /etc/homelab-agent/settings.defaults.json ]]; then
    /usr/local/bin/merge-settings.py /etc/homelab-agent/settings.defaults.json "${SETTINGS_FILE}"
fi

# Configure dedicated SSH directory staged from /config/ssh (read-only mount)
mkdir -p /root/.ssh /root/.config
chmod 700 /root/.ssh
touch /root/.config/ssh_known_hosts
chmod 644 /root/.config/ssh_known_hosts
ln -sfn /root/.config/ssh_known_hosts /root/.ssh/known_hosts

if [[ -d /config/ssh ]]; then
    shopt -s nullglob
    for src in /config/ssh/*; do
        [[ -f "${src}" ]] || continue
        name="$(basename "${src}")"
        if [[ "${name}" == "known_hosts" ]]; then
            while IFS= read -r line || [[ -n "${line}" ]]; do
                [[ -z "${line}" ]] && continue
                grep -Fxq -- "${line}" /root/.config/ssh_known_hosts || printf '%s\n' "${line}" >> /root/.config/ssh_known_hosts
            done < "${src}"
        else
            dest="/root/.ssh/${name}"
            cp -f "${src}" "${dest}"
            case "${name}" in
                *.pub|config) chmod 644 "${dest}" ;;
                *) chmod 600 "${dest}" ;;
            esac
        fi
    done
    shopt -u nullglob
fi

# Stage read-only credential directories into strict-permission destinations
stage_readonly_dir() {
    local src_dir="$1"
    local dest_dir="$2"
    local file_mode="${3:-600}"

    mkdir -p "${dest_dir}"
    chmod 700 "${dest_dir}"
    if [[ -d "${src_dir}" ]]; then
        shopt -s nullglob
        for src in "${src_dir}"/*; do
            [[ -f "${src}" ]] || continue
            local name
            name="$(basename "${src}")"
            cp -f "${src}" "${dest_dir}/${name}"
            chmod "${file_mode}" "${dest_dir}/${name}"
        done
        shopt -u nullglob
    fi
}

stage_readonly_dir /config/kube /root/.kube 600
stage_readonly_dir /config/talos /root/.talos 600

# Stage bundled homelab-harness plugin into persistent agy_data without overwriting user state
PLUGIN_SRC="/etc/homelab-agent/plugin"
PLUGIN_DEST="${HOME}/.gemini/config/plugins/homelab-harness"
if [[ -d "${PLUGIN_SRC}" ]]; then
    mkdir -p "${PLUGIN_DEST}"
    for item in plugin.json rules skills hooks.json hooks bin; do
        if [[ -e "${PLUGIN_SRC}/${item}" ]]; then
            ln -sfn "${PLUGIN_SRC}/${item}" "${PLUGIN_DEST}/${item}"
        fi
    done

    # Generate zero-secret mcp_config.json based on configured environment variables
    python3 - "${PLUGIN_DEST}/mcp_config.json" <<'PY'
import json
import os
import sys

out_path = sys.argv[1]
servers = {}

if os.environ.get("GRAFANA_URL") and os.environ.get("GRAFANA_SERVICE_ACCOUNT_TOKEN"):
    servers["grafana"] = {
        "command": "/etc/homelab-agent/plugin/bin/mcp-grafana.sh",
    }

if os.environ.get("GITLAB_TOKEN") or os.environ.get("GITLAB_PERSONAL_ACCESS_TOKEN"):
    servers["gitlab"] = {
        "command": "/etc/homelab-agent/plugin/bin/mcp-gitlab.sh",
    }

if os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN"):
    servers["github"] = {
        "command": "/etc/homelab-agent/plugin/bin/mcp-github.sh",
    }

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump({"mcpServers": servers}, fh, indent=2)
    fh.write("\n")
PY
fi

# Configure Git identity and env-backed credential helper (tokens stay in env only)
git config --global credential.helper /usr/local/bin/git-credential-env
if [[ -n "${GIT_USER_NAME:-}" ]]; then
    git config --global user.name "${GIT_USER_NAME}"
fi
if [[ -n "${GIT_USER_EMAIL:-}" ]]; then
    git config --global user.email "${GIT_USER_EMAIL}"
fi

# Sync mise tools on container startup (unset GITLAB_TOKEN so public gitlab.com glab releases do not 401)
echo "Syncing mise tools..."
if ! env -u GITLAB_TOKEN -u MISE_GITLAB_TOKEN mise install --yes; then
    echo "WARNING: One or more mise tools failed to install. Continuing startup..." >&2
fi
mise reshim || true

# Keep container alive and ensure agy server stays running once authenticated
trap 'agy server stop 2>/dev/null || true; exit 0' TERM INT

while true; do
    if agy login --status >/dev/null 2>&1; then
        if ! agy server status 2>/dev/null | grep -q '^Status: running$'; then
            agy server start || true
        fi
    fi
    sleep 5 &
    wait $!
done
