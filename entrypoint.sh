#!/usr/bin/env bash
set -euo pipefail

CONFIG_DIR="${HOME}/.gemini/antigravity-cli"
SETTINGS_FILE="${CONFIG_DIR}/settings.json"

mkdir -p "${CONFIG_DIR}"

# Seed default settings only on first run so user customizations persist
if [[ ! -f "${SETTINGS_FILE}" ]]; then
    cat > "${SETTINGS_FILE}" <<'EOF'
{
  "agentMode": "auto"
}
EOF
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
