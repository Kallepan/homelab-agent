# Homelab Agent (`agy`) Container

Runs Google Antigravity CLI (`agy`) persistently inside a single Docker container behind Traefik at `https://agy.infra.home.arpa`, with direct access to your host's Docker socket (suited for rootless / non-root Docker hosts), `mise`-managed DevOps binaries, dedicated SSH keys, Git tokens, and a mounted workspace for managing homelab configs.

## Architecture

- **`ttyd` + `tmux` + `agy` (port `7681`)**: Served over HTTPS/WebSockets via Traefik.
  - Wrapping `agy` in a detached `tmux` session keeps the agent alive 24/7 even when you close the browser tab.
- **Direct Docker socket (`DOCKER_SOCK_PATH`)**: Includes both `docker` and `docker compose` CLIs connected directly to your host Docker socket so `agy` can inspect, troubleshoot, and manage stacks.
- **Rootless Docker UID mapping**: The container runs as UID `0` (`root`), which maps directly to your unprivileged host user on rootless Docker—avoiding `permission denied` errors on `0600` rootless sockets and host-owned `/workspace` mounts.
- **Tools via `mise`**: A baseline [mise.toml](mise.toml) is baked in at `/etc/mise/config.toml` and synced into the persistent `mise_data` volume on startup (inside `tmux`, so the web UI stays immediately reachable).

## Quickstart

1. Copy the environment template and update values:
   ```bash
   cp .env.example .env
   ```
   Set a strong `TTYD_CREDENTIAL` (`username:password`), verify `DOCKER_SOCK_PATH` matches your host socket (`/run/user/<uid>/docker.sock` for rootless Docker, or `/var/run/docker.sock` for standard Docker), and set `HOMELAB_CONFIGS_PATH` and `AGENT_SSH_PATH` (dedicated directory—do **not** point at your host `~/.ssh`).

2. Verify your external `proxy` Docker network exists (created by your Traefik stack), then build and start:
   ```bash
   docker compose up -d --build
   ```

3. Open `https://agy.infra.home.arpa` in your browser and sign in with your `TTYD_CREDENTIAL` (if configured).

## First-Time Google AI Pro Login

On first startup, the container syncs `mise` tools and then checks if `agy` is authenticated. If not, it launches the headless login flow automatically:

1. Copy the sign-in URL printed in the web terminal.
2. Open it in your browser and sign in with your **Google AI Pro** account.
3. Copy the authorization code and paste it back into the web terminal.

Credentials, `settings.json`, conversation history, and interactively added MCP servers are persisted in the `agy_data` Docker volume (`/root/.gemini`).

> **Default settings**: On first boot, `entrypoint.sh` creates `/root/.gemini/antigravity-cli/settings.json` with `{"agentMode": "auto"}` if it does not already exist. Existing files are never overwritten.

## Configuration

### Dedicated SSH Keys (`AGENT_SSH_PATH`)
Place dedicated, least-privilege agent SSH keys (and optional `config` / `known_hosts`) in your `AGENT_SSH_PATH` folder (default `./ssh`). The container mounts it read-only at `/config/ssh` and copies files into `/root/.ssh` on startup with strict permissions (`700` dir, `600` private keys, `644` `*.pub` and `config`). `known_hosts` is merged into a writable file persisted on the `agent_config` volume.

### Git Identity & HTTPS Credentials
Set these optional variables in `.env`:
- `GIT_USER_NAME` / `GIT_USER_EMAIL` — applied via `git config --global` on startup.
- `GITHUB_TOKEN` — exported for `gh` and MCPs, and served to Git HTTPS (`github.com`) via `/usr/local/bin/git-credential-env`.
- `GITLAB_TOKEN` / `GITLAB_HOST` (defaults to `gitlab.com`) — exported for `glab` and MCPs, and served to Git HTTPS for `GITLAB_HOST` via `/usr/local/bin/git-credential-env`.

Tokens are read from the environment on demand and never written to disk in plaintext. Interactive `gh auth login` / `glab auth login` state persists in the `agent_config` volume (`/root/.config`).

### MCP Servers (Interactive)
Add MCP servers interactively using `agy mcp add` or `/mcp` inside a session—everything persists in `agy_data` (`/root/.gemini`). With `node` (`npx`), `uv` (`uvx`), and `docker` preconfigured, stdio, containerized, and remote HTTP MCP servers all work out of the box.

### Binaries via `mise`
The baseline [mise.toml](mise.toml) installs:
`gh`, `glab`, `node` (`npx`), `uv` (`uvx`), `yq`, `kubectl`, `helm`, `terraform`, `k9s`, `sops`, `age`, `tflint`, `opentofu`, `talosctl`, `jq`, `argocd`, `ansible`, `just`.

- Installed binaries persist in `mise_data` (`/root/.local/share/mise`), so subsequent boots and rebuilds are fast.
- Add or pin extra tools anytime with `mise use -g <tool>` (persisted in `agent_config` at `/root/.config/mise/config.toml`).
- Because `/root/.local/share/mise/shims` is on `PATH`, all tools are immediately available to both `tmux` and `agy`.

## Useful Commands & Shortcuts

- **Docker management**: Both `docker` (e.g., `docker ps`, `docker logs <container>`) and `docker compose` are available directly against the mounted socket.
- **Detached shell / extra panes (`tmux`)**:
  - `Ctrl+b c` — open a new shell window inside the container
  - `Ctrl+b n` / `Ctrl+b p` — switch between windows
  - `Ctrl+b [` — scrollback mode (`q` to exit); mouse scrolling is also enabled
- **Scheduled autonomous checks**: Use `/schedule` inside `agy` to run recurring monitoring or config-audit tasks.
- **Optional web/mobile Remote Control**: Run `/remote-control` inside `agy` if you also want to steer the session from Antigravity Mobile or `antigravity.google.com`.

## CI/CD (GitHub Actions & GHCR)

The workflow at [docker-build.yml](.github/workflows/docker-build.yml) validates the shell scripts and `docker-compose.yml`, then builds a `linux/amd64` image and publishes it to GitHub Container Registry (`ghcr.io/<owner>/<repo>`) using the built-in `GITHUB_TOKEN` (no extra secrets required).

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

- **Protect the web terminal**: Always set `TTYD_CREDENTIAL` in `.env` **or** attach a Traefik authentication middleware (e.g., BasicAuth, Authelia, Authentik) to the `agy` router. If `TTYD_CREDENTIAL` is empty, the entrypoint prints a warning to stderr.
- **Socket blast radius**: Direct Docker socket access grants full control over everything managed by that Docker daemon (including restarting/removing containers, reading sibling containers' env vars, and exec'ing into them). On rootless Docker, this is bounded to the unprivileged host user rather than host `root`, which significantly reduces host-escape risk—still keep `agy.infra.home.arpa` LAN/VPN-only and protected by auth.
- **Dedicated SSH keys**: Always keep `AGENT_SSH_PATH` pointed at a dedicated folder with scoped deploy keys rather than your personal host `~/.ssh`.
