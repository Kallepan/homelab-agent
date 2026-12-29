#!/usr/bin/env python3
"""Read-only Docker & Docker Compose triage snapshot."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys


def run_cmd(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    except OSError as exc:
        return 127, "", str(exc)


def parse_ps_lines(raw_jsonl: str) -> list[dict]:
    containers: list[dict] = []
    for line in raw_jsonl.splitlines():
        line = line.strip()
        if not line:
            continue
        containers.append(json.loads(line))
    return containers


def classify_containers(containers: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split containers into (healthy_running, flagged)."""
    healthy: list[dict] = []
    flagged: list[dict] = []
    for c in containers:
        state = str(c.get("State", "")).lower()
        status = str(c.get("Status", "")).lower()
        is_flagged = (
            state != "running"
            or "unhealthy" in status
            or "restarting" in status
            or "health: starting" in status
        )
        if is_flagged:
            flagged.append(c)
        else:
            healthy.append(c)
    return healthy, flagged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Docker & Compose triage snapshot (never prints Config.Env).")
    parser.add_argument("--tail", type=int, default=40, help="Log lines to fetch for flagged or targeted containers (default: 40).")
    parser.add_argument("--container", default="", help="Inspect logs and state for a specific container name.")
    args = parser.parse_args(argv)

    if not shutil.which("docker"):
        print("ERROR: docker CLI not installed.", file=sys.stderr)
        return 1

    rc, ps_raw, err = run_cmd(["docker", "ps", "-a", "--format", "{{json .}}"])
    if rc != 0:
        print(f"ERROR: Could not reach Docker daemon: {err}", file=sys.stderr)
        return 1

    containers = parse_ps_lines(ps_raw)
    healthy, flagged = classify_containers(containers)

    print(f"=== Containers ({len(containers)} total, {len(healthy)} running/healthy, {len(flagged)} flagged) ===")
    for c in containers:
        marker = "[!]" if c in flagged else "[ok]"
        print(f"  {marker} {c.get('Names', '?')}\t{c.get('Status', '?')}\t{c.get('Image', '?')}")

    rc, stats_out, err = run_cmd(["docker", "stats", "--no-stream"])
    print("\n=== Resource Stats ===")
    print(stats_out if rc == 0 else f"ERROR: {err}")

    targets: list[str] = []
    if args.container:
        targets = [args.container]
    else:
        targets = [str(c.get("Names", "")) for c in flagged if c.get("Names")]

    for name in targets:
        print(f"\n=== Details: {name} ===")
        rc, state_raw, err = run_cmd(["docker", "inspect", "--format", "{{json .State}}", name])
        if rc == 0:
            try:
                state_obj = json.loads(state_raw)
                compact = {
                    k: state_obj.get(k)
                    for k in ("Status", "Running", "Restarting", "OOMKilled", "ExitCode", "Error", "StartedAt", "FinishedAt")
                }
                if isinstance(state_obj.get("Health"), dict):
                    compact["HealthStatus"] = state_obj["Health"].get("Status")
                print(json.dumps(compact, indent=2))
            except ValueError:
                print(state_raw)
        else:
            print(f"State ERROR: {err}")

        rc, logs_out, err = run_cmd(["docker", "logs", "--tail", str(args.tail), name])
        print(f"\n-- Logs (tail {args.tail}) --")
        if rc == 0:
            combined = "\n".join(part for part in (logs_out, err) if part)
            print(combined or "(no log output)")
        else:
            print(f"Logs ERROR: {err}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
