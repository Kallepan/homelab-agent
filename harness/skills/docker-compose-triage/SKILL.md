---
name: docker-compose-triage
description: >-
  Use this skill when inspecting unhealthy, restarting, or unreachable Docker
  containers or Docker Compose stacks, or when validating Compose YAML changes
  for a GitLab Merge Request.
---

# Docker & Docker Compose Triage (Read-Only)

Direct Docker socket access is restricted to read-only inspection. Never run `docker compose up/down/restart`, `docker run/exec/rm/stop/restart`, or `docker system prune`.

## Read-Only Inspection

1. **Host snapshot (preferred first step)**
   Run [docker-triage.py](./scripts/docker-triage.py) for a single compact read-only snapshot (container health, resource stats, and state/logs for flagged containers—never prints `.Config.Env`):
   ```bash
   ./scripts/docker-triage.py
   ```
   Optional flags: `--tail <N>`, `--container <name>`.

2. **List containers and health states**
   ```bash
   docker ps -a --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}'
   docker stats --no-stream
   ```

2. **Inspect logs and container state**
   ```bash
   docker logs --tail 200 <container>
   docker inspect --format '{{json .State}}' <container> | jq .
   docker inspect --format '{{json .NetworkSettings.Networks}}' <container> | jq .
   docker inspect --format '{{json .Mounts}}' <container> | jq .
   ```
   Do **not** dump full `.Config.Env` into chat because it may contain secrets.

3. **Inspect Compose stack state**
   ```bash
   docker compose -f <compose-file> ps
   docker compose -f <compose-file> logs --tail 100
   ```

## Local Compose Validation (Before MR)

After editing a Compose file on a feature branch in `/workspace`:
```bash
docker compose -f <compose-file> config --quiet
```
Also verify image tags are pinned appropriately, healthchecks are defined for critical services, and no plaintext secrets are added inline (use SOPS-encrypted env files or external secret references).

Once validated, open a GitLab MR using the `gitops-mr` skill.
