#!/usr/bin/env bash
set -u

cd /workspace || exit 1

# Sync mise tools visibly inside tmux on startup
# Unset GITLAB_TOKEN during install so mise does not send a self-hosted/scoped token to public gitlab.com for glab
echo "Syncing mise tools..."
if ! env -u GITLAB_TOKEN -u MISE_GITLAB_TOKEN mise install --yes; then
    echo "WARNING: One or more mise tools failed to install. Continuing startup..." >&2
fi
mise reshim || true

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
        bash
    fi
done

# Safely parse AGY_FLAGS into an array (defaults to --mode auto)
RAW_FLAGS="${AGY_FLAGS:---mode auto}"
read -r -a AGY_FLAGS_ARR <<< "${RAW_FLAGS}"

# Main persistent loop so exiting agy keeps the tmux session recoverable
while true; do
    echo ""
    echo "Starting: agy ${AGY_FLAGS_ARR[*]}"
    agy "${AGY_FLAGS_ARR[@]}"
    EXIT_CODE=$?

    echo ""
    echo "agy exited with status ${EXIT_CODE}."
    read -r -p "Press Enter to restart agy, or type 'bash' for a shell: " CHOICE
    if [[ "${CHOICE}" == "bash" ]]; then
        bash
    fi
done
