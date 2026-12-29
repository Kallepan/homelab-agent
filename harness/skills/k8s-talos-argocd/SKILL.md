---
name: k8s-talos-argocd
description: >-
  Use this skill when diagnosing Kubernetes, Talos Linux, Helm, or ArgoCD
  issues or when validating Kubernetes/Helm/Kustomize manifests locally before
  opening a GitLab Merge Request.
---

# Kubernetes, Talos & ArgoCD (Read-Only)

All live cluster, node, and ArgoCD operations are strictly read-only. Never run `apply`, `delete`, `patch`, `edit`, `upgrade`, `sync`, `reboot`, or `reset`.

## Read-Only Live Diagnostics

1. **Cluster & workload overview (`kubectl`)**
   ```bash
   kubectl config current-context
   kubectl get nodes -o wide
   kubectl get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded
   kubectl get events -A --sort-by='.lastTimestamp' | tail -n 50
   ```
   Drill down into a specific workload:
   ```bash
   kubectl -n <ns> describe pod <pod>
   kubectl -n <ns> logs <pod> --tail=200
   kubectl -n <ns> logs <pod> --previous --tail=200
   kubectl -n <ns> top pod <pod>
   ```

2. **ArgoCD drift and sync state (`argocd`)**
   ```bash
   argocd app list
   argocd app get <app>
   argocd app diff <app>
   argocd app manifests <app>
   ```

3. **Talos node health (`talosctl`)**
   ```bash
   talosctl health
   talosctl services -n <node-ip>
   talosctl dmesg -n <node-ip> | tail -n 100
   talosctl logs <service> -n <node-ip> --tail 100
   talosctl get members
   ```

## Local Manifest Validation (Before MR)

Run these read-only checks against edited files in `/workspace`:
- **Kustomize**: `kubectl kustomize <path/to/overlay> > /dev/null`
- **Helm**: `helm lint <path/to/chart>` and `helm template <release> <path/to/chart> -f <values.yaml> > /dev/null`
- **Server diff (optional, read-only)**: `kubectl diff -k <path/to/overlay>`

Once validated, commit on a feature branch and open a GitLab MR using the `gitops-mr` skill.
