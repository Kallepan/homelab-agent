IMAGE := env_var_or_default("AGENT_IMAGE_REPO", "ghcr.io/kallepan/homelab-agent")
PLATFORM := env_var_or_default("PLATFORM", "linux/amd64")
GHCR_USER := env_var_or_default("GHCR_USER", "kallepan")

default:
    @just --list

# Validate shell scripts, harness plugin/skills/hooks, and Compose config
validate:
    #!/usr/bin/env bash
    set -euo pipefail
    bash -n entrypoint.sh start-agent.sh git-credential-env harness/bin/*.sh harness/skills/*/scripts/*.sh
    python3 -m unittest discover -s tests -v
    if docker compose version >/dev/null 2>&1; then
        docker compose --env-file .env.example config > /dev/null
        echo "compose config: OK"
    else
        echo "compose config: skipped (docker compose plugin not available)"
    fi

# Log in to GHCR using GITHUB_TOKEN or gh auth token
login:
    #!/usr/bin/env bash
    set -euo pipefail
    token="${GITHUB_TOKEN:-}"
    if [[ -z "${token}" ]] && command -v gh >/dev/null 2>&1; then
        token="$(gh auth token 2>/dev/null || true)"
    fi
    if [[ -z "${token}" ]]; then
        echo "ERROR: Set GITHUB_TOKEN (with write:packages) or run 'gh auth login' first." >&2
        exit 1
    fi
    printf '%s' "${token}" | docker login ghcr.io -u "{{GHCR_USER}}" --password-stdin

# Locally build the image for {{PLATFORM}} without pushing
build *args: validate
    docker buildx build --platform "{{PLATFORM}}" --load -t "{{IMAGE}}:local" {{args}} .

# Validate, build for {{PLATFORM}}, and push sha-<7char> and latest tags (plus v* tag if HEAD is tagged) to GHCR
publish *args: validate
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "${ALLOW_DIRTY:-0}" != "1" ]] && [[ -n "$(git status --porcelain -- ':!.DS_Store')" ]]; then
        echo "ERROR: Working tree has uncommitted changes. Commit first or run with ALLOW_DIRTY=1." >&2
        exit 1
    fi
    sha_short="$(git rev-parse --short=7 HEAD)"
    sha_full="$(git rev-parse HEAD)"
    sha_tag="sha-${sha_short}"

    tag_args=(
        -t "{{IMAGE}}:${sha_tag}"
        -t "{{IMAGE}}:latest"
    )
    git_tag="$(git describe --tags --exact-match --match 'v*' HEAD 2>/dev/null || true)"
    if [[ -n "${git_tag}" ]]; then
        tag_args+=(-t "{{IMAGE}}:${git_tag}")
    fi

    docker buildx build \
        --platform "{{PLATFORM}}" \
        --push \
        --label "org.opencontainers.image.source=https://github.com/Kallepan/homelab-agent" \
        --label "org.opencontainers.image.revision=${sha_full}" \
        "${tag_args[@]}" \
        {{args}} \
        .

    echo ""
    echo "Published:"
    echo "  {{IMAGE}}:${sha_tag}"
    echo "  {{IMAGE}}:latest"
    if [[ -n "${git_tag}" ]]; then
        echo "  {{IMAGE}}:${git_tag}"
    fi

# Rebuild without Docker layer cache and publish to GHCR (fresh agy CLI and OS updates)
publish-fresh:
    just publish --no-cache
