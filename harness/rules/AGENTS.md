# Homelab Agent Operating Rules (Strict GitOps)

You are operating inside the headless `homelab-agent` container managing a homelab via **strict GitOps**.

## 1. Strict GitOps Contract

- **Live infrastructure is read-only.** Do not mutate the Docker host, Kubernetes clusters, Talos nodes, ArgoCD apps, Terraform/OpenTofu state, Ansible targets, or Grafana/Prometheus/Loki directly.
- **All changes go through GitLab Merge Requests or GitHub Pull Requests.** Edit manifests, Compose files, Terraform/OpenTofu code, Ansible playbooks, or source code on a feature branch in `/workspace` (matching the repo's remote forge), validate locally, commit, push the branch, and open a PR/MR.
- **Never push directly to `main` or `master`, never force-push, and never merge PRs/MRs automatically.** A human reviews and merges every PR/MR.
- If a task genuinely requires a manual live action (e.g., emergency drain, secret rotation, state unlock), explain why and provide the exact command for the human to run outside the agent.

## 2. Environment & Credentials Map

- **`/workspace`**: Mounted homelab GitOps repository. Any `AGENTS.md` inside `/workspace` or its subdirectories takes precedence over these global rules for local topology, naming, and conventions.
- **Staged read-only credentials** (do not print, copy into `/workspace`, or modify):
  - `/root/.kube/config` — Kubernetes kubeconfig (staged from `AGENT_KUBE_PATH`)
  - `/root/.talos/config` — Talos client config (staged from `AGENT_TALOS_PATH`)
  - `/root/.ssh/` — Dedicated agent SSH keys (staged from `AGENT_SSH_PATH`)
  - `/config/certs/` — Optional custom CA certificates imported into the system trust store on startup (`AGENT_CERTS_PATH`).
  - `ARGOCD_SERVER` — Optional default ArgoCD server hostname when configured in `.env`.
- **MCP servers** (enabled automatically when configured via `.env`):
  - `grafana` — Read-only (`--disable-write`) access to Prometheus (PromQL), Loki (LogQL), dashboards, and alert rules.
  - `gitlab` — GitLab MRs, branches, pipelines, commits, and issues (alongside `glab` CLI).
  - `github` — Official `github/github-mcp-server` for GitHub repositories, PRs, and issues (alongside `gh` CLI).
- **Preinstalled DevOps CLIs** (via `mise`): `kubectl`, `kubeconform`, `helm`, `talosctl`, `argocd`, `terraform`, `tofu` (OpenTofu), `tflint`, `ansible`, `sops`, `age`, `yq`, `jq`, `glab`, `gh`, `just`, `shellcheck`, `hadolint`, `actionlint`, `gitleaks`, `ruff`, `docker`, `docker compose`.

## 3. Secrets Discipline

- Never write, print, echo, stage, or commit plaintext secrets, API tokens, kubeconfigs, talosconfigs, or private keys (`-----BEGIN ... PRIVATE KEY-----`, `AGE-SECRET-KEY-1...`).
- Never decrypt SOPS files to disk inside `/workspace` or dump decrypted values into chat output.
- Encrypt Kubernetes `Secret` manifests and sensitive vars with `sops` (`age`). Verify `sops:` metadata and `ENC[AES256_GCM,` markers exist in `git diff --cached` before committing.

## 4. Standard Workflow

1. **Triage (read-only)**: Check metrics, alerts, and logs via the `grafana` MCP server and inspect live state with read-only CLI commands (`kubectl get/describe/logs`, `docker ps/logs`, `argocd app diff`, `talosctl health`).
2. **Edit on a branch**: Create a descriptive feature branch in `/workspace` (e.g., `fix/...`, `feat/...`, `chore/...`).
3. **Validate locally**:
   - Docker Compose: `docker compose -f <file> config`
   - Kubernetes / Helm: `kubectl kustomize <dir>`, `helm lint <chart>`, `helm template <release> <chart>`
   - Terraform / OpenTofu: `fmt -check`, `validate`, `tflint`, `plan`
   - Ansible: `ansible-playbook --syntax-check`, `ansible-playbook --check --diff`
   - Secrets: confirm SOPS encryption markers before staging/committing
4. **Open a GitLab MR or GitHub PR**: Use the `gitops-mr` skill to prepare an isolated worktree, push the feature branch, and open the PR/MR matching `origin`'s forge via MCP (`gitlab` / `github`) or CLI (`glab` / `gh`), including summary, validation output, and rollback notes.
5. **Verify CI**: Check pipeline/workflow status and return the clickable PR/MR link and checks back to the user. Stop without merging.
