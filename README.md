# Homelab Agent (`agy`) Container

Runs Google Antigravity CLI (`agy server`) persistently inside a headless Docker container (zero exposed ports), with direct access to your host's Docker socket (suited for rootless / non-root Docker hosts), `mise`-managed DevOps binaries, dedicated SSH keys, Git tokens, and a mounted workspace for managing homelab configs. Connect directly from desktop or mobile (Termux) over SSH using `agy --server`, or use `/remote-control`.

## Architecture

- **Headless `agy server`**: The container entrypoint keeps `agy`'s built-in persistent background server running once authenticated. Clients attach directly with `agy --server`—no nested terminal multiplexer, so native scrolling, text selection, and copy/paste work cleanly on Termux and desktop.
- **Bundled `homelab-harness` plugin**: Baked into `/etc/homelab-agent/plugin/` and linked into `/root/.gemini/config/plugins/homelab-harness` on startup (surviving rebuilds with the persistent `agy_data` volume). Ships strict-GitOps rules (`AGENTS.md`), focused runbook skills, `PreToolUse` guardrails, and zero-secret MCP wrappers.
- **Direct Docker socket (`DOCKER_SOCK_PATH`)**: Includes both `docker` and `docker compose` CLIs connected directly to your host Docker socket for read-only inspection and triage.
- **Rootless Docker UID mapping**: The container runs as UID `0` (`root`), which maps directly to your unprivileged host user on rootless Docker—avoiding `permission denied` errors on `0600` rootless sockets and host-owned `/workspace` mounts.
- **Tools via `mise`**: A baseline [mise.toml](mise.toml) is baked in at `/etc/mise/config.toml` and synced into the persistent `mise_data` volume on container startup.

## Quickstart

1. Copy the environment template and update values:
   ```bash
   cp .env.example .env
   ```
   Verify `DOCKER_SOCK_PATH` matches your host socket (`/run/user/<uid>/docker.sock` for rootless Docker, or `/var/run/docker.sock` for standard Docker), and set `HOMELAB_CONFIGS_PATH` and `AGENT_SSH_PATH` (dedicated directory—do **not** point at your host `~/.ssh`).

2. Build and start the container:
   ```bash
   docker compose up -d --build
   ```

3. Attach to `agy server` (see [Attaching to `agy`](#attaching-to-agy) below).

## First-Time Google AI Pro Login

On first startup, the container syncs `mise` tools and waits for authentication. When you attach for the first time, `start-agent.sh` launches the headless login flow automatically:

1. Attach via SSH / Termux.
2. Copy the sign-in URL printed in the terminal.
3. Open it in your browser and sign in with your **Google AI Pro** account.
4. Copy the authorization code and paste it back into the terminal.
5. `start-agent.sh` then starts `agy server` and attaches directly to it.

Credentials, `settings.json`, conversation history, and interactively added MCP servers are persisted in the `agy_data` Docker volume (`/root/.gemini`).

> **Default settings**: On every boot, `entrypoint.sh` runs `merge-settings.py` to seed [settings.defaults.json](settings.defaults.json) into `/root/.gemini/antigravity-cli/settings.json` (or non-destructively merge missing defaults and `permissions.allow`/`ask`/`deny` entries—including read access to `/etc/homelab-agent/plugin/` for bundled skills—without overwriting your existing choices).

## Attaching to `agy`

Attach directly to the persistent `agy server` on the Docker host:

```bash
docker exec -it homelab-agent /usr/local/bin/start-agent.sh
```

Or remotely over SSH:

```bash
ssh -t <user>@<host> 'docker exec -it homelab-agent /usr/local/bin/start-agent.sh'
```

- For rootless Docker, ensure `DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock` is set for the target user.
- Because there is no nested terminal multiplexer, native scrolling, text selection, and copy/paste work directly on desktop and mobile SSH clients (e.g., Termux).
- Run `/detach` to disconnect cleanly while active turns, subagents, and `/schedule` tasks keep running on `agy server` (closing the terminal also leaves the server running).

## Configuration

### Bundled Harness Plugin (`harness/`)
The container ships a native Antigravity plugin (`homelab-harness`) implementing **strict GitOps** (live infrastructure is read-only; all changes go through GitHub Pull Requests or GitLab Merge Requests):

- **Rules** ([harness/rules/AGENTS.md](harness/rules/AGENTS.md)): Global operating doctrine, credential map, SOPS/age secret discipline, and triage → validate → MR workflow.
- **Skills** (`harness/skills/`):
  - `gitops-mr` — end-to-end dual-forge GitHub PR & GitLab MR workflow using isolated git worktrees ([prepare-repo.sh](harness/skills/gitops-mr/scripts/prepare-repo.sh)), auto-detected validation ([repo-validate.py](harness/skills/gitops-mr/scripts/repo-validate.py)), secret audit, CI check, and PR/MR link reporting without auto-merging
  - `observability-triage` — read-only Prometheus (PromQL) & Loki (LogQL) investigations via the `grafana` MCP server
  - `k8s-talos-argocd` — read-only `kubectl`, `talosctl`, and `argocd` diagnostics ([cluster-triage.py](harness/skills/k8s-talos-argocd/scripts/cluster-triage.py)) plus Kustomize/Helm validation
  - `docker-compose-triage` — read-only container/stack inspection ([docker-triage.py](harness/skills/docker-compose-triage/scripts/docker-triage.py)) and Compose YAML validation
  - `iac-terraform-ansible` — read-only `terraform`/`tofu` planning and Ansible `--syntax-check`/`--check` dry runs
  - `sops-secrets` — safe inspection, encryption, and verification of SOPS + `age` secrets
- **Lifecycle Hooks** ([harness/hooks.json](harness/hooks.json)):
  - `guard_gitops.py` (`PreToolUse` on `run_command`) — blocks mutating live Docker/Compose, `kubectl`, `helm`, `argocd`, `talosctl`, `terraform`/`tofu`, and non-check Ansible commands, force-pushes, pushes to `main`/`master`, `gh pr merge` / `glab mr merge`, and `git commit` with staged plaintext secrets.
  - `guard_secrets_write.py` (`PreToolUse` on `write_file|edit_file`) — blocks writing plaintext private keys, `AGE-SECRET-KEY-1...`, unencrypted Kubernetes `Secret` manifests, or credential files (`.env`, `keys.txt`, `kubeconfig`, `talosconfig`) inside `/workspace`.

For local iteration without rebuilding the image, uncomment the optional `./harness:/etc/homelab-agent/plugin:ro` mount in [docker-compose.yml](docker-compose.yml).

### Dedicated SSH, Kubernetes & Talos Credentials
Place dedicated, least-privilege credentials in the folders referenced by `.env`. Each is mounted read-only under `/config/*` and staged on container startup with strict permissions (`700` dir, `600` private/config files):
- `AGENT_SSH_PATH` (default `./ssh`) → `/config/ssh` → `/root/.ssh` (`644` for `*.pub` and `config`; `known_hosts` is merged into a writable file on `agent_config`).
- `AGENT_KUBE_PATH` (default `./kube`) → `/config/kube` → `/root/.kube`
- `AGENT_TALOS_PATH` (default `./talos`) → `/config/talos` → `/root/.talos`
- `AGENT_CERTS_PATH` (default `./certs`) → `/config/certs` — optional internal CA certificates (`*.crt` / `*.pem`) imported via `update-ca-certificates` on startup and trusted across `git`, `glab`, `curl`, `uvx`, `node`/`npx`, and Go CLIs (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`, `UV_NATIVE_TLS=true`).
- `ARGOCD_SERVER` / `ARGOCD_AUTH_TOKEN` — optional default ArgoCD server hostname (without `https://`, e.g., `argocd.example.internal`) and read-only API token.

### Git Identity & HTTPS Credentials
Set these optional variables in `.env`:
- `GIT_USER_NAME` / `GIT_USER_EMAIL` — applied via `git config --global` on startup.
- `GITHUB_TOKEN` — exported for `gh` and MCPs, and served to Git HTTPS (`github.com`) via `/usr/local/bin/git-credential-env`.
- `GITLAB_TOKEN` / `GITLAB_HOST` (defaults to `gitlab.com`) — exported for `glab` and MCPs, and served to Git HTTPS for `GITLAB_HOST` via `/usr/local/bin/git-credential-env`.

Tokens are read from the environment on demand and never written to disk in plaintext. Interactive `gh auth login` / `glab auth login` state persists in the `agent_config` volume (`/root/.config`).

### MCP Servers (Bundled & Interactive)
On startup, `entrypoint.sh` generates a zero-secret `mcp_config.json` inside the `homelab-harness` plugin from wrapper scripts in `harness/bin/`:
- **`grafana`** (`harness/bin/mcp-grafana.sh`, runs `uvx mcp-grafana --disable-write`) — enabled when both `GRAFANA_URL` and `GRAFANA_SERVICE_ACCOUNT_TOKEN` are set. Provides read-only access to Prometheus, Loki, alerts, and dashboards.
- **`gitlab`** (`harness/bin/mcp-gitlab.sh`, runs `npx -y @zereight/mcp-gitlab`) — enabled when `GITLAB_TOKEN` is set (supports optional `GITLAB_API_URL` and `GITLAB_ALLOWED_PROJECT_IDS`).
- **`github`** (`harness/bin/mcp-github.sh`, runs baked-in `github-mcp-server stdio`) — enabled when `GITHUB_TOKEN` is set (supports optional `GITHUB_TOOLSETS`).

You can still add extra MCP servers interactively using `agy mcp add` or `/mcp` inside a session—everything persists in `agy_data` (`/root/.gemini`).

### Binaries via `mise`
The baseline [mise.toml](mise.toml) installs:
`gh`, `glab`, `node` (`npx`), `uv` (`uvx`), `yq`, `kubectl`, `kubeconform`, `helm`, `terraform`, `k9s`, `sops`, `age`, `tflint`, `opentofu`, `talosctl`, `jq`, `argocd`, `ansible`, `just`, `shellcheck`, `hadolint`, `actionlint`, `gitleaks`, `ruff`.

- Installed binaries persist in `mise_data` (`/root/.local/share/mise`), so subsequent boots and rebuilds are fast.
- Add or pin extra tools anytime with `mise use -g <tool>` (persisted in `agent_config` at `/root/.config/mise/config.toml`).
- Because `/root/.local/share/mise/shims` is on `PATH`, all tools are immediately available inside `agy` and container shells.

## Useful Commands & Shortcuts

- **Docker management**: Both `docker` (e.g., `docker ps`, `docker logs <container>`) and `docker compose` are available directly against the mounted socket.
- **Session management with `agy server`**:
  - `/detach` — disconnect without stopping ongoing tasks, subagents, or `/schedule` runs
  - `/resume` — switch to or resume a previous conversation (or add `-c` to `AGY_FLAGS` in `.env` to auto-resume on attach)
  - `agy server status` / `agy server restart` — inspect or restart the background server
- **Container shell**: `docker exec -it homelab-agent bash`
- **Scheduled autonomous checks**: Use `/schedule` inside `agy` to run recurring monitoring or config-audit tasks.
- **Optional web/mobile Remote Control**: Run `/remote-control` inside `agy` if you also want to steer the session from Antigravity Mobile or `antigravity.google.com`.

## CI/CD (GitHub Actions & GHCR)

The workflow at [docker-build.yml](.github/workflows/docker-build.yml) validates the shell scripts, runs the harness validation suite (`python3 -m unittest discover -s tests -v`), validates `docker-compose.yml`, then builds a `linux/amd64` image and publishes it to GitHub Container Registry (`ghcr.io/<owner>/<repo>`) using the built-in `GITHUB_TOKEN` (no extra secrets required).

### Local Build & Publish (`justfile`)
To validate, build, and push `ghcr.io/<owner>/<repo>` (`linux/amd64`) locally without using GitHub Actions minutes:

```bash
just validate        # Run shell checks, unit tests, and compose validation
just login           # Log in to ghcr.io via GITHUB_TOKEN or gh auth token
just build           # Build locally (tagged :local, not pushed)
just publish         # Validate, cross-build, and push sha-<7char> + latest (and v* tag if present)
just publish-fresh   # Same as publish, with --no-cache for fresh agy CLI and OS updates
```

Override defaults via environment variables if needed: `AGENT_IMAGE_REPO`, `PLATFORM`, `GHCR_USER`, or `ALLOW_DIRTY=1`.

- **Triggers**:
  - Push to `main` or `v*` tags (builds and pushes `latest` on default branch, branch/tag/semver/SHA tags)
  - Pull requests targeting `main` (validates and builds without pushing)
  - Weekly Sunday `03:00 UTC` schedule (`no-cache: true` to pick up fresh `agy` CLI releases and OS security updates)
  - Manual run via **workflow_dispatch**
- **Pulling the prebuilt image on your homelab host**:
  1. Set `AGENT_IMAGE=ghcr.io/<owner>/<repo>:latest` in `.env`.
  2. If the GHCR package is private, authenticate once with a GitHub PAT that has `read:packages`:
     ```bash
     docker login ghcr.io
     ```
  3. Pull and restart:
     ```bash
     docker compose pull && docker compose up -d
     ```

## Security Notes

- **Zero exposed ports**: The container does not expose any HTTP or SSH ports. Access goes exclusively through your host's SSH server (over LAN or VPN such as WireGuard/Tailscale) or optional Antigravity Remote Control.
- **Socket blast radius**: Direct Docker socket access grants full control over everything managed by that Docker daemon (including restarting/removing containers, reading sibling containers' env vars, and exec'ing into them). `guard_gitops.py` enforces read-only CLI usage at the agent layer, and running rootless Docker bounds socket access to an unprivileged host user rather than host `root`.
- **Dedicated SSH keys**: Always keep `AGENT_SSH_PATH` pointed at a dedicated folder with scoped deploy keys rather than your personal host `~/.ssh`.
