#!/usr/bin/env python3
"""PreToolUse hook blocking writes of plaintext secrets, private keys, and credential files."""

from __future__ import annotations

import json
import os
import re
import sys

PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
)
AGE_SECRET_KEY_RE = re.compile(r"AGE-SECRET-KEY-1[A-Z0-9]+")
YAML_KIND_SECRET_RE = re.compile(r"(?m)^\s*kind\s*:\s*['\"]?Secret['\"]?\s*$")
YAML_SECRET_DATA_RE = re.compile(r"(?m)^\s*(?:data|stringData)\s*:")
SOPS_META_RE = re.compile(r"(?m)^sops\s*:")
SOPS_ENC_RE = re.compile(r"ENC\[AES256_GCM,")

FORBIDDEN_WORKSPACE_NAMES = {
    ".env", "age.key", "keys.txt", "kubeconfig", "talosconfig",
}
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.template", ".env.sample"}


def emit(decision: str, reason: str = "") -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload))
    sys.exit(0)


def collect_written_texts(tool_name: str, args: dict) -> list[str]:
    texts: list[str] = []
    if tool_name == "write_file":
        content = args.get("Content")
        if isinstance(content, str):
            texts.append(content)
    elif tool_name == "edit_file":
        replacement = args.get("Replacement")
        if isinstance(replacement, str):
            texts.append(replacement)
        edits = args.get("Edits")
        if isinstance(edits, list):
            for edit in edits:
                if isinstance(edit, dict) and isinstance(edit.get("Replacement"), str):
                    texts.append(edit["Replacement"])
    return texts


def is_in_workspace(path: str) -> bool:
    norm = os.path.normpath(path)
    return norm == "/workspace" or norm.startswith("/workspace/")


def main() -> None:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except (ValueError, OSError):
        emit("allow")

    tool_call = payload.get("toolCall") or {}
    tool_name = tool_call.get("name") or ""
    args = tool_call.get("args") or {}
    path = args.get("Path") or ""

    if isinstance(path, str) and path:
        base = os.path.basename(path)
        lower_base = base.lower()
        if is_in_workspace(path) and (
            lower_base in FORBIDDEN_WORKSPACE_NAMES
            or (
                lower_base.startswith(".env.")
                and lower_base not in ALLOWED_ENV_TEMPLATES
                and not lower_base.endswith(".enc")
            )
        ):
            emit(
                "deny",
                f"Secret safety policy: writing credential file '{path}' inside /workspace is blocked. "
                "Use SOPS-encrypted files or stage credentials read-only outside /workspace.",
            )

    texts = collect_written_texts(tool_name, args)
    combined = "\n".join(texts)

    if PRIVATE_KEY_RE.search(combined):
        emit(
            "deny",
            "Secret safety policy: refusing to write plaintext private key material.",
        )
    if AGE_SECRET_KEY_RE.search(combined):
        emit(
            "deny",
            "Secret safety policy: refusing to write a plaintext age secret key.",
        )

    if isinstance(path, str) and path.endswith((".yml", ".yaml")):
        is_k8s_secret = bool(YAML_KIND_SECRET_RE.search(combined) and YAML_SECRET_DATA_RE.search(combined))
        has_sops = bool(SOPS_META_RE.search(combined) and SOPS_ENC_RE.search(combined))
        if is_k8s_secret and not has_sops:
            emit(
                "deny",
                f"Secret safety policy: refusing to write unencrypted Kubernetes Secret '{path}'. "
                "Encrypt secrets with sops (age) so sops: metadata and ENC[AES256_GCM, markers are present.",
            )

    emit("allow")


if __name__ == "__main__":
    main()
