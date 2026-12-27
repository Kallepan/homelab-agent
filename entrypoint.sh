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

# Start detached tmux session on boot so the agent stays alive without an open browser tab
if ! tmux has-session -t agy 2>/dev/null; then
    tmux new-session -d -s agy -c /workspace /usr/local/bin/start-agent.sh
fi

TTYD_ARGS=(-W -p 7681 -t 'titleFixed=Homelab Agent (agy)' -t 'fontSize=14')

if [[ -n "${TTYD_CREDENTIAL:-}" ]]; then
    TTYD_ARGS+=(-c "${TTYD_CREDENTIAL}")
else
    echo "WARNING: TTYD_CREDENTIAL is not set. Anyone who can reach https://agy.infra.home.arpa will have terminal access unless Traefik auth middleware protects this route." >&2
fi

exec ttyd "${TTYD_ARGS[@]}" tmux new-session -A -s agy -c /workspace /usr/local/bin/start-agent.sh
