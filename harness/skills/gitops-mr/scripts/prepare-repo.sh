#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 <repo-url-or-path> <branch-name> [workspace-root]" >&2
    exit 1
fi

REPO_INPUT="$1"
BRANCH="$2"
WORKSPACE_ROOT="${3:-/workspace}"

case "${BRANCH}" in
    main|master|refs/heads/main|refs/heads/master)
        echo "ERROR: Refusing to use protected branch '${BRANCH}'. Choose a feature branch (e.g. feat/..., fix/..., chore/...)." >&2
        exit 1
        ;;
esac

if [[ -z "${BRANCH}" ]]; then
    echo "ERROR: Branch name must not be empty." >&2
    exit 1
fi

mkdir -p "${WORKSPACE_ROOT}"

GITLAB_HOST_VAL="${GITLAB_HOST:-gitlab.com}"
CLONE_URL=""
REPO_DIR=""

if [[ "${REPO_INPUT}" == github:* ]]; then
    slug="${REPO_INPUT#github:}"
    slug="${slug%.git}"
    CLONE_URL="https://github.com/${slug}.git"
    repo_name="$(basename "${slug}")"
    REPO_DIR="${WORKSPACE_ROOT}/${repo_name}"
elif [[ "${REPO_INPUT}" == gitlab:* ]]; then
    slug="${REPO_INPUT#gitlab:}"
    slug="${slug%.git}"
    CLONE_URL="https://${GITLAB_HOST_VAL}/${slug}.git"
    repo_name="$(basename "${slug}")"
    REPO_DIR="${WORKSPACE_ROOT}/${repo_name}"
elif [[ "${REPO_INPUT}" =~ ^(https?|ssh|file):// || "${REPO_INPUT}" == git@* ]]; then
    CLONE_URL="${REPO_INPUT}"
    stripped="${REPO_INPUT%/}"
    stripped="${stripped%.git}"
    repo_name="$(basename "${stripped##*:}")"
    REPO_DIR="${WORKSPACE_ROOT}/${repo_name}"
elif [[ -d "${REPO_INPUT}" ]]; then
    REPO_DIR="$(cd "${REPO_INPUT}" && pwd)"
elif [[ -d "${WORKSPACE_ROOT}/${REPO_INPUT}" ]]; then
    REPO_DIR="$(cd "${WORKSPACE_ROOT}/${REPO_INPUT}" && pwd)"
else
    echo "ERROR: Could not resolve repository '${REPO_INPUT}'. Provide a URL, github:owner/repo, gitlab:group/repo, or existing directory." >&2
    exit 1
fi

if [[ ! -d "${REPO_DIR}/.git" ]]; then
    if [[ -n "${CLONE_URL}" ]]; then
        git clone "${CLONE_URL}" "${REPO_DIR}" >&2
    else
        echo "ERROR: Directory '${REPO_DIR}' is not a git repository." >&2
        exit 1
    fi
fi

git -C "${REPO_DIR}" fetch origin --prune >&2

# Detect default branch
DEFAULT_BRANCH=""
if origin_head="$(git -C "${REPO_DIR}" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null)"; then
    DEFAULT_BRANCH="${origin_head#origin/}"
elif git -C "${REPO_DIR}" show-ref --verify --quiet refs/remotes/origin/main; then
    DEFAULT_BRANCH="main"
elif git -C "${REPO_DIR}" show-ref --verify --quiet refs/remotes/origin/master; then
    DEFAULT_BRANCH="master"
elif head_branch="$(git -C "${REPO_DIR}" symbolic-ref --short HEAD 2>/dev/null)"; then
    DEFAULT_BRANCH="${head_branch}"
fi

if [[ -z "${DEFAULT_BRANCH}" ]]; then
    echo "ERROR: Could not determine default branch for '${REPO_DIR}'." >&2
    exit 1
fi

# Detect forge from raw configured origin URL (avoid insteadOf rewriting)
ORIGIN_URL="$(git -C "${REPO_DIR}" config --get remote.origin.url 2>/dev/null || git -C "${REPO_DIR}" remote get-url origin 2>/dev/null || true)"
ORIGIN_HOST=""
if [[ "${ORIGIN_URL}" =~ ^[a-zA-Z]+://([^/@]+@)?([^/:]+) ]]; then
    ORIGIN_HOST="${BASH_REMATCH[2]}"
elif [[ "${ORIGIN_URL}" =~ ^[^@]+@([^:]+): ]]; then
    ORIGIN_HOST="${BASH_REMATCH[1]}"
fi

FORGE="unknown"
origin_host_lc="$(printf '%s' "${ORIGIN_HOST}" | tr '[:upper:]' '[:lower:]')"
gitlab_host_lc="$(printf '%s' "${GITLAB_HOST_VAL}" | tr '[:upper:]' '[:lower:]')"
if [[ "${origin_host_lc}" == "github.com" ]]; then
    FORGE="github"
elif [[ "${origin_host_lc}" == "${gitlab_host_lc}" || "${origin_host_lc}" == *gitlab* ]]; then
    FORGE="gitlab"
fi

# Create or reuse an isolated worktree for the branch
repo_base="$(basename "${REPO_DIR}")"
safe_branch="$(printf '%s' "${BRANCH}" | tr '/:' '--')"
WORKTREE_DIR="${WORKSPACE_ROOT}/.worktrees/${repo_base}-${safe_branch}"
mkdir -p "${WORKSPACE_ROOT}/.worktrees"

if [[ -d "${WORKTREE_DIR}" ]]; then
    current_wt_branch="$(git -C "${WORKTREE_DIR}" symbolic-ref --short HEAD 2>/dev/null || true)"
    if [[ "${current_wt_branch}" != "${BRANCH}" ]]; then
        echo "ERROR: Worktree '${WORKTREE_DIR}' already exists on branch '${current_wt_branch}' (expected '${BRANCH}')." >&2
        exit 1
    fi
elif git -C "${REPO_DIR}" show-ref --verify --quiet "refs/heads/${BRANCH}"; then
    git -C "${REPO_DIR}" worktree add "${WORKTREE_DIR}" "${BRANCH}" >&2
else
    git -C "${REPO_DIR}" worktree add -b "${BRANCH}" "${WORKTREE_DIR}" "origin/${DEFAULT_BRANCH}" >&2
fi

printf 'REPO_DIR=%s\n' "${REPO_DIR}"
printf 'WORKTREE_DIR=%s\n' "${WORKTREE_DIR}"
printf 'BRANCH=%s\n' "${BRANCH}"
printf 'DEFAULT_BRANCH=%s\n' "${DEFAULT_BRANCH}"
printf 'FORGE=%s\n' "${FORGE}"
printf 'ORIGIN_URL=%s\n' "${ORIGIN_URL}"
