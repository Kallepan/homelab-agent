---
name: observability-triage
description: >-
  Use this skill when investigating alerts, latency, errors, restarts, resource
  exhaustion, or log anomalies using the read-only Grafana MCP server
  (Prometheus PromQL and Loki LogQL).
---

# Observability Triage (Grafana / Prometheus / Loki)

Use the read-only `grafana` MCP server (`--disable-write`) to gather evidence before inspecting individual workloads or proposing GitOps changes.

## Steps

1. **Discover available datasources and active alerts**
   - List Grafana datasources to confirm the Prometheus and Loki UIDs.
   - Check firing/pending alerts to establish scope, severity, and affected namespace/host/service.

2. **Query Prometheus (PromQL) for signals**
   Keep queries narrow and time-bounded (`15m`–`1h` initially):
   - Scrape/target health: `up == 0`
   - Pod restarts: `increase(kube_pod_container_status_restarts_total[1h]) > 0`
   - Failing/unhealthy pods: `kube_pod_status_phase{phase=~"Pending|Failed|Unknown"} == 1`
   - CPU / memory pressure: `container_memory_working_set_bytes` vs `kube_pod_container_resource_limits{resource="memory"}`
   - Disk pressure: `(node_filesystem_avail_bytes / node_filesystem_size_bytes) < 0.15`
   - Adjust metric/label names to match what Prometheus actually exposes.

3. **Discover Loki labels before querying logs**
   - List available label names and values (`namespace`, `app`, `pod`, `container`, `host`, `job`) so stream selectors stay selective.
   - Always pass an explicit time window and a modest line limit when querying logs.

4. **Query Loki (LogQL) around the incident window**
   - Filter to the affected stream first: `{namespace="<ns>", app="<app>"} |= "error"`
   - Use case-insensitive regex only after narrowing the stream: `|~ "(?i)(error|panic|fatal|oom|timeout)"`
   - Check log rate spikes if needed: `sum by (app) (rate({namespace="<ns>"} |= "error" [5m]))`

5. **Correlate with live cluster/host state**
   Pair metric/log timestamps with read-only inspection via `k8s-talos-argocd` or `docker-compose-triage` skills.

6. **Summarize findings before acting**
   Present the root cause, supporting metric/log evidence (with timestamps), and the proposed GitOps fix. If a configuration change is needed, proceed with the `gitops-mr` skill.
