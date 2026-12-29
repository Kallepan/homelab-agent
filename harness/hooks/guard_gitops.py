#!/usr/bin/env python3
"""PreToolUse hook enforcing strict GitOps read-only live access and secret safety."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PROTECTED_BRANCHES = {"main", "master"}

DOCKER_DENY = {
    "run", "exec", "rm", "rmi", "stop", "kill", "restart", "pause", "unpause",
    "start", "create", "update", "rename", "cp", "commit", "build", "push",
    "pull", "load", "import", "prune", "swarm", "service", "stack", "buildx",
}
DOCKER_GROUP_DENY = {
    "system": {"prune"},
    "volume": {"rm", "remove", "prune", "create"},
    "network": {"rm", "remove", "prune", "create", "connect", "disconnect"},
    "container": {"rm", "stop", "kill", "restart", "start", "prune", "exec", "run", "create", "pause", "unpause", "update", "rename", "cp", "commit"},
    "image": {"rm", "remove", "prune", "build", "push", "pull", "load", "import", "tag"},
}
COMPOSE_DENY = {
    "up", "down", "restart", "stop", "start", "kill", "rm", "exec", "run",
    "pull", "build", "push", "create", "scale", "pause", "unpause",
}

KUBECTL_DENY = {
    "apply", "create", "delete", "edit", "patch", "replace", "scale",
    "autoscale", "rollout", "drain", "cordon", "uncordon", "taint", "label",
    "annotate", "set", "expose", "run", "exec", "cp", "debug", "attach",
}

HELM_DENY = {"install", "upgrade", "uninstall", "delete", "rollback", "test", "push"}

ARGOCD_GROUP_DENY = {
    "app": {"sync", "delete", "create", "set", "unset", "patch", "rollback", "terminate-op", "actions", "edit"},
    "cluster": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "repo": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "proj": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "account": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "cert": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "repocreds": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
    "gpg": {"add", "rm", "delete", "set", "create", "update", "rotate", "edit"},
}

TALOS_DENY = {
    "apply-config", "apply", "upgrade", "upgrade-k8s", "reset", "reboot",
    "shutdown", "bootstrap", "patch", "edit", "wipe",
}
TALOS_GROUP_DENY = {
    "etcd": {"remove-member", "forfeit-leadership", "leave"},
}

TF_DENY = {"apply", "destroy", "import", "taint", "untaint", "force-unlock"}
TF_GROUP_DENY = {
    "state": {"rm", "mv", "push", "replace-provider"},
    "workspace": {"new", "delete"},
}

ANSIBLE_READONLY_MODULES = {"ping", "setup", "gather_facts"}

FORBIDDEN_SECRET_EXACT = {
    ".env", "keys.txt", "age.key", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
    "kubeconfig", "talosconfig",
}
FORBIDDEN_SECRET_SUFFIXES = (".key", ".pem", ".p12", ".pfx")
PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
)
AGE_SECRET_KEY_RE = re.compile(r"AGE-SECRET-KEY-1[A-Z0-9]+")
YAML_KIND_SECRET_RE = re.compile(r"(?m)^\s*kind\s*:\s*['\"]?Secret['\"]?\s*$")
YAML_SECRET_DATA_RE = re.compile(r"(?m)^\s*(?:data|stringData)\s*:")
SOPS_META_RE = re.compile(r"(?m)^sops\s*:")
SOPS_ENC_RE = re.compile(r"ENC\[AES256_GCM,")

GLOBAL_VALUE_FLAGS = {
    "docker": {"-H", "--host", "--context", "-c", "--config", "-l", "--log-level", "--tlscacert", "--tlscert", "--tlskey"},
    "docker-compose": {"-f", "--file", "-p", "--project-name", "--project-directory", "--env-file", "--profile", "--ansi", "--progress"},
    "kubectl": {"-n", "--namespace", "--context", "--cluster", "--user", "--kubeconfig", "-s", "--server", "--token", "--as", "--as-group", "--cache-dir", "-v", "--v", "--request-timeout", "--certificate-authority", "--client-certificate", "--client-key"},
    "helm": {"-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-apiserver", "--kube-token", "--kube-ca-file", "--registry-config", "--repository-cache", "--repository-config", "--burst-limit"},
    "argocd": {"--server", "--auth-token", "--config", "--grpc-web-root-path", "--header", "--server-crt", "--port-forward-namespace", "--kube-context", "--logformat", "--loglevel"},
    "talosctl": {"-n", "--nodes", "-e", "--endpoints", "--talosconfig", "-c", "--context", "--cluster", "--namespace"},
    "terraform": {"-chdir"},
    "tofu": {"-chdir"},
    "git": {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"},
    "gh": {"-R", "--repo", "--hostname"},
    "glab": {"-R", "--repo", "--hostname"},
    "ansible-playbook": {"-i", "--inventory", "--inventory-file", "-l", "--limit", "-t", "--tags", "--skip-tags", "-u", "--user", "-e", "--extra-vars", "--vault-password-file", "--vault-id", "-f", "--forks", "--private-key", "--key-file", "-b", "--become-method", "--become-user"},
    "ansible": {"-i", "--inventory", "--inventory-file", "-l", "--limit", "-u", "--user", "-e", "--extra-vars", "-a", "--args", "-m", "--module-name", "--vault-password-file", "--vault-id", "-f", "--forks", "--private-key", "--key-file", "--become-method", "--become-user"},
}


def emit(decision: str, reason: str = "") -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload))
    sys.exit(0)


def deny(reason: str) -> None:
    emit("deny", reason)


def extract_segments(cmd: str) -> list[str]:
    """Split a shell command on top-level operators and extract $(...) / backtick subshells."""
    segments: list[str] = []
    subshells: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(cmd)

    while i < n:
        ch = cmd[i]
        if ch == "\\" and not in_single and i + 1 < n:
            buf.append(ch)
            buf.append(cmd[i + 1])
            i += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue

        if not in_single:
            if ch == "$" and i + 1 < n and cmd[i + 1] == "(":
                depth = 1
                j = i + 2
                inner: list[str] = []
                while j < n and depth > 0:
                    if cmd[j] == "(":
                        depth += 1
                    elif cmd[j] == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    inner.append(cmd[j])
                    j += 1
                subshells.append("".join(inner))
                buf.append(cmd[i : j + 1])
                i = j + 1
                continue
            if ch == "`":
                j = i + 1
                inner = []
                while j < n and cmd[j] != "`":
                    if cmd[j] == "\\" and j + 1 < n:
                        inner.append(cmd[j + 1])
                        j += 2
                        continue
                    inner.append(cmd[j])
                    j += 1
                subshells.append("".join(inner))
                buf.append(cmd[i : j + 1])
                i = j + 1
                continue

        if not in_single and not in_double:
            if ch in (";", "\n"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                i += 1
                continue
            if ch in ("&", "|"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                if i + 1 < n and cmd[i + 1] == ch:
                    i += 2
                else:
                    i += 1
                continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)

    for sub in subshells:
        segments.extend(extract_segments(sub))
    return segments


def tokenize(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def strip_prefixes(tokens: list[str]) -> list[str]:
    """Strip leading VAR=val assignments and wrapper commands."""
    i = 0
    wrappers = {"sudo", "env", "command", "nohup", "timeout", "exec", "time"}
    while i < len(tokens):
        tok = tokens[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
            i += 1
            continue
        base = os.path.basename(tok)
        if base in wrappers:
            i += 1
            # Skip wrapper flags and timeout duration / env args
            while i < len(tokens):
                wt = tokens[i]
                if base == "env" and wt in ("-u", "-C", "-S") and i + 1 < len(tokens):
                    i += 2
                    continue
                if base == "env" and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", wt):
                    i += 1
                    continue
                if base == "sudo" and wt in ("-u", "-g", "-C", "-D", "-h", "-p") and i + 1 < len(tokens):
                    i += 2
                    continue
                if base == "timeout" and wt in ("-s", "-k", "--signal", "--kill-after") and i + 1 < len(tokens):
                    i += 2
                    continue
                if wt.startswith("-"):
                    i += 1
                    continue
                if base == "timeout" and re.match(r"^\d+(\.\d+)?[smhd]?$", wt):
                    i += 1
                    break
                break
            continue
        break
    return tokens[i:]


def extract_subcommands(tokens: list[str], tool_key: str) -> tuple[list[str], dict[str, str]]:
    """Return non-flag positional tokens after skipping tool global flags, plus captured global flag values."""
    value_flags = GLOBAL_VALUE_FLAGS.get(tool_key, set())
    positionals: list[str] = []
    captured: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            positionals.extend(tokens[i + 1 :])
            break
        if tok.startswith("-"):
            if "=" in tok:
                flag, val = tok.split("=", 1)
                if flag in value_flags:
                    captured[flag] = val
                i += 1
                continue
            if tok in value_flags and i + 1 < len(tokens):
                captured[tok] = tokens[i + 1]
                i += 2
                continue
            i += 1
            continue
        positionals.append(tok)
        i += 1
    return positionals, captured


def git_repo_dir(captured: dict[str, str], cwd: str) -> str:
    return captured.get("-C") or captured.get("--work-tree") or cwd or os.getcwd()


def get_current_git_branch(repo_dir: str) -> str | None:
    try:
        res = subprocess.run(
            ["git", "-C", repo_dir, "symbolic-ref", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def check_staged_secrets(repo_dir: str) -> str | None:
    try:
        names_res = subprocess.run(
            ["git", "-C", repo_dir, "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if names_res.returncode != 0:
        return None

    files = [line.strip() for line in names_res.stdout.splitlines() if line.strip()]
    if not files:
        return None

    for rel_path in files:
        base = os.path.basename(rel_path)
        lower_base = base.lower()
        if lower_base in FORBIDDEN_SECRET_EXACT or (
            lower_base.startswith(".env.")
            and lower_base not in {".env.example", ".env.template", ".env.sample"}
            and not lower_base.endswith(".enc")
        ):
            return f"Blocked git commit: staged credential file '{rel_path}' must not be committed in plaintext."
        if lower_base.endswith(FORBIDDEN_SECRET_SUFFIXES) and ".sops." not in lower_base and not lower_base.endswith(".enc"):
            return f"Blocked git commit: staged key/certificate file '{rel_path}' looks like plaintext secret material."

        if rel_path.endswith((".yml", ".yaml")):
            try:
                blob_res = subprocess.run(
                    ["git", "-C", repo_dir, "show", f":{rel_path}"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError):
                blob_res = None
            if blob_res and blob_res.returncode == 0:
                content = blob_res.stdout
                is_k8s_secret = bool(YAML_KIND_SECRET_RE.search(content) and YAML_SECRET_DATA_RE.search(content))
                is_secret_named = "secret" in lower_base
                has_sops = bool(SOPS_META_RE.search(content) and SOPS_ENC_RE.search(content))
                if (is_k8s_secret or is_secret_named) and not has_sops:
                    return (
                        f"Blocked git commit: staged YAML '{rel_path}' appears to be an unencrypted secret "
                        "(missing SOPS metadata / ENC[AES256_GCM, markers). Encrypt with sops before committing."
                    )

    try:
        diff_res = subprocess.run(
            ["git", "-C", repo_dir, "diff", "--cached", "-U0"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if diff_res.returncode == 0:
        for line in diff_res.stdout.splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            added = line[1:]
            if PRIVATE_KEY_RE.search(added):
                return "Blocked git commit: staged diff contains a plaintext private key header."
            if AGE_SECRET_KEY_RE.search(added):
                return "Blocked git commit: staged diff contains a plaintext age secret key."

    return None


def check_docker(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "docker")
    if not pos:
        return None
    sub = pos[0]
    if sub == "compose":
        cpos, _ = extract_subcommands(pos[1:], "docker-compose")
        if cpos and cpos[0] in COMPOSE_DENY:
            return f"Strict GitOps policy: 'docker compose {cpos[0]}' is blocked. Validate with 'docker compose config' and submit changes via a GitLab MR."
        return None
    if sub in DOCKER_DENY:
        return f"Strict GitOps policy: 'docker {sub}' mutates live host state and is blocked. Use read-only inspection and submit changes via a GitLab MR."
    if sub in DOCKER_GROUP_DENY and len(pos) > 1 and pos[1] in DOCKER_GROUP_DENY[sub]:
        return f"Strict GitOps policy: 'docker {sub} {pos[1]}' mutates live host state and is blocked."
    return None


def check_compose(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "docker-compose")
    if pos and pos[0] in COMPOSE_DENY:
        return f"Strict GitOps policy: 'docker-compose {pos[0]}' is blocked. Validate with 'docker-compose config' and submit changes via a GitLab MR."
    return None


def check_kubectl(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "kubectl")
    if pos and pos[0] in KUBECTL_DENY:
        return f"Strict GitOps policy: 'kubectl {pos[0]}' mutates live cluster state and is blocked. Edit manifests in /workspace and open a GitLab MR."
    return None


def check_helm(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "helm")
    if pos and pos[0] in HELM_DENY:
        return f"Strict GitOps policy: 'helm {pos[0]}' mutates live cluster state and is blocked. Validate with 'helm lint' / 'helm template' and open a GitLab MR."
    return None


def check_argocd(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "argocd")
    if len(pos) >= 2 and pos[0] in ARGOCD_GROUP_DENY and pos[1] in ARGOCD_GROUP_DENY[pos[0]]:
        return f"Strict GitOps policy: 'argocd {pos[0]} {pos[1]}' mutates ArgoCD state and is blocked. Use read-only diff/get/list and open a GitLab MR."
    return None


def check_talosctl(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "talosctl")
    if not pos:
        return None
    if pos[0] in TALOS_DENY:
        return f"Strict GitOps policy: 'talosctl {pos[0]}' mutates Talos nodes and is blocked. Submit config changes via a GitLab MR."
    if len(pos) >= 2 and pos[0] in TALOS_GROUP_DENY and pos[1] in TALOS_GROUP_DENY[pos[0]]:
        return f"Strict GitOps policy: 'talosctl {pos[0]} {pos[1]}' mutates etcd state and is blocked."
    return None


def check_terraform(binary: str, args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, binary)
    if not pos:
        return None
    if pos[0] in TF_DENY:
        return f"Strict GitOps policy: '{binary} {pos[0]}' mutates infrastructure/state and is blocked. Run '{binary} plan' and submit changes via a GitLab MR."
    if len(pos) >= 2 and pos[0] in TF_GROUP_DENY and pos[1] in TF_GROUP_DENY[pos[0]]:
        return f"Strict GitOps policy: '{binary} {pos[0]} {pos[1]}' mutates Terraform/OpenTofu state or workspaces and is blocked."
    return None


def check_ansible_playbook(args: list[str]) -> str | None:
    if any(tok in ("--help", "-h", "--version") for tok in args):
        return None
    dry_run_flags = {"--check", "-C", "--syntax-check", "--list-tasks", "--list-hosts", "--list-tags"}
    if not any(tok in dry_run_flags for tok in args):
        return (
            "Strict GitOps policy: 'ansible-playbook' must be run in read-only mode "
            "(--check, --syntax-check, --list-tasks, --list-hosts, or --list-tags)."
        )
    return None


def check_ansible(args: list[str]) -> str | None:
    if any(tok in ("--help", "-h", "--version") for tok in args):
        return None
    if any(tok in ("--check", "-C", "--list-hosts") for tok in args):
        return None
    _, captured = extract_subcommands(args, "ansible")
    module = captured.get("-m") or captured.get("--module-name")
    if module in ANSIBLE_READONLY_MODULES:
        return None
    return (
        "Strict GitOps policy: ad-hoc 'ansible' must use --check/-C, --list-hosts, "
        f"or a read-only module ({', '.join(sorted(ANSIBLE_READONLY_MODULES))})."
    )


def check_git(args: list[str], cwd: str) -> str | None:
    pos, captured = extract_subcommands(args, "git")
    if not pos:
        return None
    sub = pos[0]
    sub_args = args[args.index(sub) + 1 :] if sub in args else pos[1:]
    repo_dir = git_repo_dir(captured, cwd)

    if sub == "push":
        if any(tok in ("--help", "-h") for tok in sub_args):
            return None
        for tok in sub_args:
            if tok in ("-f", "--force", "--force-with-lease", "--force-if-includes"):
                return "Strict GitOps policy: force-pushing is blocked."
            if tok.startswith("--force-with-lease="):
                return "Strict GitOps policy: force-pushing is blocked."
        ref_pos, _ = extract_subcommands(sub_args, "")
        refspecs = ref_pos[1:] if len(ref_pos) > 1 else []
        for ref in refspecs:
            if ref.startswith("+"):
                return f"Strict GitOps policy: force refspec '{ref}' is blocked."
            target = ref.split(":", 1)[1] if ":" in ref else ref
            normalized = target.removeprefix("refs/heads/")
            if normalized in PROTECTED_BRANCHES:
                return f"Strict GitOps policy: direct push to protected branch '{normalized}' is blocked. Push a feature branch and open a GitLab MR."
            if normalized == "HEAD":
                branch = get_current_git_branch(repo_dir)
                if branch in PROTECTED_BRANCHES:
                    return f"Strict GitOps policy: pushing HEAD while on protected branch '{branch}' is blocked."
        if not refspecs:
            branch = get_current_git_branch(repo_dir)
            if branch in PROTECTED_BRANCHES:
                return f"Strict GitOps policy: direct push from protected branch '{branch}' is blocked. Create a feature branch and open a GitLab MR."

    if sub == "commit":
        if any(tok in ("--help", "-h") for tok in sub_args):
            return None
        return check_staged_secrets(repo_dir)

    return None


def check_gh(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "gh")
    if len(pos) >= 2 and pos[0] == "pr" and pos[1] == "merge":
        return "Strict GitOps policy: 'gh pr merge' is blocked. A human must review and merge Pull Requests in GitHub."
    return None


def check_glab(args: list[str]) -> str | None:
    pos, _ = extract_subcommands(args, "glab")
    if len(pos) >= 2 and pos[0] == "mr" and pos[1] == "merge":
        return "Strict GitOps policy: 'glab mr merge' is blocked. A human must review and merge Merge Requests in GitLab."
    return None


def evaluate_segment(segment: str, cwd: str) -> str | None:
    tokens = strip_prefixes(tokenize(segment))
    if not tokens:
        return None
    binary = os.path.basename(tokens[0])
    args = tokens[1:]

    if binary == "docker":
        return check_docker(args)
    if binary == "docker-compose":
        return check_compose(args)
    if binary == "kubectl":
        return check_kubectl(args)
    if binary == "helm":
        return check_helm(args)
    if binary == "argocd":
        return check_argocd(args)
    if binary == "talosctl":
        return check_talosctl(args)
    if binary in ("terraform", "tofu"):
        return check_terraform(binary, args)
    if binary == "ansible-playbook":
        return check_ansible_playbook(args)
    if binary == "ansible":
        return check_ansible(args)
    if binary == "git":
        return check_git(args, cwd)
    if binary == "gh":
        return check_gh(args)
    if binary == "glab":
        return check_glab(args)
    return None


def main() -> None:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except (ValueError, OSError):
        emit("allow")

    tool_call = payload.get("toolCall") or {}
    args = tool_call.get("args") or {}
    cmd = args.get("CommandLine") or ""
    cwd = payload.get("cwd") or os.getcwd()

    if not isinstance(cmd, str) or not cmd.strip():
        emit("allow")

    for segment in extract_segments(cmd):
        reason = evaluate_segment(segment, cwd)
        if reason:
            deny(reason)

    emit("allow")


if __name__ == "__main__":
    main()
