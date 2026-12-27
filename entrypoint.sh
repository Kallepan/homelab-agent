#!/usr/bin/env bash
set -euo pipefail

CONFIG_DIR="/home/agent/.gemini/antigravity-cli"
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
