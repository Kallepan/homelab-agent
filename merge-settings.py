#!/usr/bin/env python3
"""Seed or non-destructively merge homelab-agent default agy settings.json."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path


def union_list(existing: list, defaults: list) -> list:
    merged = list(existing)
    seen = {json.dumps(item, sort_keys=True) for item in merged}
    for item in defaults:
        key = json.dumps(item, sort_keys=True)
        if key not in seen:
            merged.append(item)
            seen.add(key)
    return merged


def merge_settings(defaults: dict, target: dict) -> dict:
    result = dict(target)

    for key, value in defaults.items():
        if key == "permissions" and isinstance(value, dict):
            existing_perms = result.get("permissions")
            perms = dict(existing_perms) if isinstance(existing_perms, dict) else {}
            for pkey, pval in value.items():
                if pkey in ("allow", "ask", "deny") and isinstance(pval, list):
                    existing_list = perms.get(pkey) if isinstance(perms.get(pkey), list) else []
                    perms[pkey] = union_list(existing_list, pval)
                else:
                    perms.setdefault(pkey, pval)
            result["permissions"] = perms
        elif key == "trustedWorkspaces" and isinstance(value, list):
            existing_ws = result.get("trustedWorkspaces") if isinstance(result.get("trustedWorkspaces"), list) else []
            result["trustedWorkspaces"] = union_list(existing_ws, value)
        else:
            result.setdefault(key, value)

    existing_status_line = result.get("statusLine")
    if (
        "statusLine" not in defaults
        and isinstance(existing_status_line, dict)
        and existing_status_line.get("type", "") == ""
        and existing_status_line.get("command", "") == ""
    ):
        result.pop("statusLine", None)

    return result


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".settings.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <defaults.json> <target-settings.json>", file=sys.stderr)
        return 1

    defaults_path = Path(sys.argv[1])
    target_path = Path(sys.argv[2])

    with defaults_path.open("r", encoding="utf-8") as fh:
        defaults = json.load(fh)

    if not target_path.exists():
        write_atomic(target_path, defaults)
        return 0

    try:
        with target_path.open("r", encoding="utf-8") as fh:
            existing = json.load(fh)
    except (ValueError, OSError) as exc:
        print(f"WARNING: Could not parse '{target_path}' ({exc}); leaving existing file untouched.", file=sys.stderr)
        return 0

    if not isinstance(existing, dict):
        print(f"WARNING: '{target_path}' is not a JSON object; leaving existing file untouched.", file=sys.stderr)
        return 0

    merged = merge_settings(defaults, existing)
    if merged != existing:
        write_atomic(target_path, merged)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
