#!/usr/bin/env bash
set -u

cd /workspace || exit 1

# First-run authentication check for Google AI Pro
while ! agy login --status >/dev/null 2>&1; do
    echo "============================================================"
    echo " Homelab Agent - Google AI Pro Sign-In Required"
    echo "============================================================"
    echo "Opening the headless login flow (no local browser needed)."
    echo "Open the URL printed below in your browser, sign in with"
    echo "your Google AI Pro account, and paste the authorization code."
    echo ""
    agy login --no-browser
    LOGIN_STATUS=$?

    if agy login --status >/dev/null 2>&1; then
        echo ""
        echo "Authentication successful! Credentials saved in ~/.gemini."
        break
    fi

    echo ""
    echo "Login did not complete (exit code: ${LOGIN_STATUS})."
    read -r -p "Press Enter to retry login, or type 'bash' for a shell: " CHOICE
    if [[ "${CHOICE}" == "bash" ]]; then
        exec bash
    fi
done

# Ensure the persistent background agy server is running
if ! agy server status 2>/dev/null | grep -q '^Status: running$'; then
    echo "Starting agy server..."
    agy server start
fi

# Safely parse optional AGY_FLAGS into an array (empty defers agentMode to settings.json)
RAW_FLAGS="${AGY_FLAGS:-}"
AGY_FLAGS_ARR=()
if [[ -n "${RAW_FLAGS}" ]]; then
    read -r -a AGY_FLAGS_ARR <<< "${RAW_FLAGS}"
fi

# Attach directly to agy server (use /detach to disconnect while tasks keep running)
exec agy --server ${AGY_FLAGS_ARR[@]+"${AGY_FLAGS_ARR[@]}"} "$@"
