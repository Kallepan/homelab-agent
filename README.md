# Homelab Agent (`agy`) Container

Runs Google Antigravity CLI (`agy`) persistently inside a headless Docker container (zero exposed ports), with direct access to your host's Docker socket (suited for rootless / non-root Docker hosts), `mise`-managed DevOps binaries, dedicated SSH keys, Git tokens, and a mounted workspace for managing homelab configs. Connect from desktop or mobile (Termux) over SSH into the persistent `tmux` session, or use `/remote-control`.

## Architecture

- **Headless `tmux` + `agy`**: The container entrypoint keeps a detached `tmux` session named `agy` running `/usr/local/bin/start-agent.sh` in `/workspace`. No web server or open ports are exposed.
- **Direct Docker socket (`DOCKER_SOCK_PATH`)**: Includes both `docker` and `docker compose` CLIs connected directly to your host Docker socket so `agy` can inspect, troubleshoot, and manage stacks.
- **Rootless Docker UID mapping**: The container runs as UID `0` (`root`), which maps directly to your unprivileged host user on rootless Docker—avoiding `permission denied` errors on `0600` rootless sockets and host-owned `/workspace` mounts.
- **Tools via `mise`**: A baseline [mise.toml](mise.toml) is baked in at `/etc/mise/config.toml` and synced into the persistent `mise_data` volume on startup inside `tmux`.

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

3. Attach to the persistent `agy` session over SSH (see [Connecting (Desktop SSH & Termux)](#connecting-desktop-ssh--termux) below).

## First-Time Google AI Pro Login

On first startup, the container syncs `mise` tools and checks if `agy` is authenticated. If not, it launches the headless login flow automatically inside the `agy` `tmux` session:

1. Attach to the session via SSH / Termux.
2. Copy the sign-in URL printed in the terminal.
3. Open it in your browser and sign in with your **Google AI Pro** account.
4. Copy the authorization code and paste it back into the terminal.

Credentials, `settings.json`, conversation history, and interactively added MCP servers are persisted in the `agy_data` Docker volume (`/root/.gemini`).

> **Default settings**: On first boot, `entrypoint.sh` creates `/root/.gemini/antigravity-cli/settings.json` with `{"agentMode": "auto"}` if it does not already exist. Existing files are never overwritten.

## Connecting (Desktop SSH & Termux)

Connect over SSH and attach directly to the persistent `agy` `tmux` session:

1. **On Termux, install OpenSSH and set up key-based login** (skip `pkg install` on desktop):
   ```bash
   pkg update && pkg install openssh
   ssh-keygen -t ed25519
   ssh-copy-id ubuntu@<docker-host>
   ```

2. **Attach to the running `agy` session** (SSH as `ubuntu`, targeting rootless Docker under `service`):
   ```bash
   ssh -t ubuntu@<docker-host> 'sudo -Hu service bash -lc "export DOCKER_HOST=unix:///run/user/\$(id -u)/docker.sock; exec docker exec -it homelab-agent tmux new-session -A -s agy -c /workspace /usr/local/bin/start-agent.sh"'
   ```
   > **Note**: `ubuntu` needs `sudo` access to run commands as `service` (you will be prompted for your `sudo` password unless configured with `NOPASSWD`).

3. **Add a shortcut function** in `~/.bashrc` (Termux or desktop):
   ```bash
   agy() {
     ssh -t ubuntu@<docker-host> 'sudo -Hu service bash -lc "export DOCKER_HOST=unix:///run/user/\$(id -u)/docker.sock; exec docker exec -it homelab-agent tmux new-session -A -s agy -c /workspace /usr/local/bin/start-agent.sh"'
   }
   ```
   Then run `source ~/.bashrc` and reconnect anytime with just `agy`.

4. **Quick Termux tips**:
   - Use the extra-keys row above the keyboard for `CTRL`, `ESC`, and `TAB`.
   - Pinch to zoom to adjust font size comfortably.
   - **Copying text**: OSC 52 clipboard sync is enabled (copying in `tmux` or `agy` copies directly to your clipboard over SSH). For native Android long-press selection handles in Termux, press `Ctrl+b m` to toggle `tmux` mouse mode OFF (press `Ctrl+b m` again to turn scrolling back ON).
   - Detach safely without stopping the agent using `Ctrl+b d` (or simply close Termux).
   - Connect over your LAN or VPN (WireGuard/Tailscale) when away from home.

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
  - `Ctrl+b m` — toggle mouse mode OFF/ON (handy for native text selection; hold `Shift`/`Option` on desktop)
  - `Ctrl+b d` — detach without stopping `agy`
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

- **Zero exposed ports**: The container does not expose any HTTP or SSH ports. Access goes exclusively through your host's SSH server (over LAN or VPN such as WireGuard/Tailscale) or optional Antigravity Remote Control.
- **Socket blast radius**: Direct Docker socket access grants full control over everything managed by that Docker daemon (including restarting/removing containers, reading sibling containers' env vars, and exec'ing into them). On rootless Docker, this is bounded to the unprivileged host user rather than host `root`, which significantly reduces host-escape risk.
- **Dedicated SSH keys**: Always keep `AGENT_SSH_PATH` pointed at a dedicated folder with scoped deploy keys rather than your personal host `~/.ssh`.
