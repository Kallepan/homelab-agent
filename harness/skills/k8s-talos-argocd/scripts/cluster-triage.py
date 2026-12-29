#!/usr/bin/env python3
"""Read-only Kubernetes, ArgoCD, and Talos triage snapshot."""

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


def summarize_unhealthy_pods(pods_payload: dict) -> list[str]:
    """Return compact lines for non-healthy or restarting pods from kubectl get pods -o json."""
    issues: list[str] = []
    for item in pods_payload.get("items", []):
        meta = item.get("metadata") or {}
        status = item.get("status") or {}
        ns = meta.get("namespace", "default")
        name = meta.get("name", "unknown")
        phase = status.get("phase", "Unknown")

        statuses = (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or [])
        restarts = sum(int(cs.get("restartCount") or 0) for cs in statuses)
        not_ready = [cs.get("name", "?") for cs in statuses if not cs.get("ready", False)]
        reasons: list[str] = []
        for cs in statuses:
            state = cs.get("state") or {}
            waiting = state.get("waiting") or {}
            terminated = state.get("terminated") or {}
            if waiting.get("reason"):
                reasons.append(f"{cs.get('name', '?')}:{waiting['reason']}")
            elif terminated.get("reason") and terminated.get("exitCode", 0) != 0:
                reasons.append(f"{cs.get('name', '?')}:{terminated['reason']}(exit={terminated.get('exitCode')})")

        is_problem = (
            phase not in ("Running", "Succeeded")
            or (phase == "Running" and bool(not_ready))
            or restarts > 0
        )
        if is_problem:
            detail_parts = [f"phase={phase}"]
            if not_ready:
                detail_parts.append(f"not_ready={','.join(not_ready)}")
            if restarts:
                detail_parts.append(f"restarts={restarts}")
            if reasons:
                detail_parts.append(f"reasons={','.join(reasons)}")
            issues.append(f"  - {ns}/{name}: {' '.join(detail_parts)}")
    return issues


def summarize_argocd_apps(apps_payload: list | dict) -> tuple[int, list[str]]:
    """Return (total_apps, list_of_degraded_or_out_of_sync_lines)."""
    items = apps_payload if isinstance(apps_payload, list) else apps_payload.get("items", [])
    issues: list[str] = []
    for app in items:
        meta = app.get("metadata") or {}
        status = app.get("status") or {}
        name = meta.get("name", "unknown")
        sync_status = (status.get("sync") or {}).get("status", "Unknown")
        health_status = (status.get("health") or {}).get("status", "Unknown")
        if sync_status != "Synced" or health_status != "Healthy":
            issues.append(f"  - {name}: sync={sync_status} health={health_status}")
    return len(items), issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Kubernetes, ArgoCD, and Talos triage snapshot.")
    parser.add_argument("-n", "--namespace", default="", help="Scope pod/event checks to one namespace.")
    parser.add_argument("--events", type=int, default=30, help="Number of recent Warning events to show (default: 30).")
    parser.add_argument("--skip-argocd", action="store_true", help="Skip ArgoCD checks.")
    parser.add_argument("--skip-talos", action="store_true", help="Skip Talos checks.")
    args = parser.parse_args(argv)

    print("=== Kubernetes ===")
    if not shutil.which("kubectl"):
        print("SKIP: kubectl not installed.")
    else:
        rc, ctx, err = run_cmd(["kubectl", "config", "current-context"])
        if rc != 0:
            print(f"SKIP: kubectl context unavailable ({err or 'not configured'}).")
        else:
            print(f"Context: {ctx}")
            rc, nodes, err = run_cmd(["kubectl", "get", "nodes", "-o", "wide"])
            print("\n-- Nodes --")
            print(nodes if rc == 0 else f"ERROR: {err}")

            ns_args = ["-n", args.namespace] if args.namespace else ["-A"]
            rc, pods_raw, err = run_cmd(["kubectl", "get", "pods", *ns_args, "-o", "json"])
            print("\n-- Unhealthy / Restarting Pods --")
            if rc != 0:
                print(f"ERROR: {err}")
            else:
                try:
                    issues = summarize_unhealthy_pods(json.loads(pods_raw))
                    print("\n".join(issues) if issues else "All pods Running/Succeeded, Ready, and 0 restarts.")
                except ValueError as exc:
                    print(f"ERROR: failed to parse pod JSON: {exc}")

            rc, events_out, err = run_cmd(
                ["kubectl", "get", "events", *ns_args, "--field-selector=type=Warning", "--sort-by=.lastTimestamp"]
            )
            print(f"\n-- Recent Warning Events (last {args.events}) --")
            if rc != 0:
                print(f"ERROR: {err}")
            elif not events_out or "No resources found" in events_out:
                print("None.")
            else:
                lines = events_out.splitlines()
                print("\n".join(lines[-args.events:] if len(lines) > args.events else lines))

    if not args.skip_argocd:
        print("\n=== ArgoCD ===")
        if not shutil.which("argocd"):
            print("SKIP: argocd not installed.")
        else:
            rc, apps_raw, err = run_cmd(["argocd", "app", "list", "-o", "json"])
            if rc != 0:
                print(f"SKIP/ERROR: {err or 'argocd unavailable'}")
            else:
                try:
                    total, issues = summarize_argocd_apps(json.loads(apps_raw))
                    print(f"Total apps: {total}")
                    print("\n".join(issues) if issues else "All apps Synced and Healthy.")
                except ValueError as exc:
                    print(f"ERROR: failed to parse argocd JSON: {exc}")

    if not args.skip_talos:
        print("\n=== Talos ===")
        if not shutil.which("talosctl"):
            print("SKIP: talosctl not installed.")
        else:
            rc, members, err = run_cmd(["talosctl", "get", "members"])
            print("-- Members --")
            print(members if rc == 0 else f"SKIP/ERROR: {err}")
            if rc == 0:
                rc, health, err = run_cmd(["talosctl", "health", "--wait-timeout", "15s"], timeout=30)
                print("\n-- Health --")
                print(health if rc == 0 else f"ERROR: {err}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
