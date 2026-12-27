# Homelab Agent (`agy`) Container

Runs Google Antigravity CLI (`agy`) persistently inside a single Docker container behind Traefik at `https://agy.infra.home.arpa`, with direct access to your host's Docker socket (suited for rootless / non-root Docker hosts) and a mounted workspace for managing homelab configs.

## Architecture

- **`ttyd` + `tmux` + `agy` (port `7681`)**: Served over HTTPS/WebSockets via Traefik.
  - Why not `agy --hub` behind Traefik? `agy --hub` binds strictly to `127.0.0.1` and enforces localhost `Host`/`Origin` validation plus a per-launch `#t=<token>` hash, which causes `401`/`403` errors when accessed through an external hostname like `agy.infra.home.arpa`.
  - Wrapping `agy` in a detached `tmux` session keeps the agent alive 24/7 even when you close the browser tab.
- **Direct Docker socket (`DOCKER_SOCK_PATH`)**: Includes both `docker` and `docker compose` CLIs connected directly to your host Docker socket so `agy` can inspect, troubleshoot, and manage stacks.
- **Rootless Docker UID mapping**: The container runs as UID `0` (`root`), which maps directly to your unprivileged host user on rootless Docker—avoiding `permission denied` errors on `0600` rootless sockets and host-owned `/workspace` mounts.

## Quickstart

1. Copy the environment template and update values:
   ```bash
   cp .env.example .env
   ```
   Set a strong `TTYD_CREDENTIAL` (`username:password`), verify `DOCKER_SOCK_PATH` matches your host socket (`/run/user/<uid>/docker.sock` for rootless Docker, or `/var/run/docker.sock` for standard Docker), and point `HOMELAB_CONFIGS_PATH` at the host directory containing your homelab configs / GitOps repo.

2. Verify your external `proxy` Docker network exists (created by your Traefik stack), then build and start:
   ```bash
   docker compose up -d --build
   ```

3. Open `https://agy.infra.home.arpa` in your browser and sign in with your `TTYD_CREDENTIAL` (if configured).

## First-Time Google AI Pro Login

On first startup, the container detects that `agy` is not authenticated yet and launches the headless login flow automatically:

1. Copy the sign-in URL printed in the web terminal.
2. Open it in your browser and sign in with your **Google AI Pro** account.
3. Copy the authorization code and paste it back into the web terminal.

Credentials, `settings.json`, and conversation history are persisted in the `agy_data` Docker volume (`/root/.gemini`), so logins survive container restarts and rebuilds.

> **Default settings**: On first boot, `entrypoint.sh` creates `/root/.gemini/antigravity-cli/settings.json` with `{"agentMode": "auto"}` if it does not already exist. Existing files are never overwritten.

## Useful Commands & Shortcuts

- **Docker management**: Inside the agent terminal or via `agy`, both `docker` (e.g., `docker ps`, `docker logs <container>`, `docker inspect <container>`) and `docker compose` are available directly against the mounted socket.
- **Detached shell / extra panes (`tmux`)**:
  - `Ctrl+b c` — open a new shell window inside the container
  - `Ctrl+b n` / `Ctrl+b p` — switch between windows
  - `Ctrl+b [` — scrollback mode (`q` to exit); mouse scrolling is also enabled
- **Scheduled autonomous checks**: Use `/schedule` inside `agy` to run recurring monitoring or config-audit tasks.
- **Optional web/mobile Remote Control**: Run `/remote-control` inside `agy` if you also want to steer the session from Antigravity Mobile or `antigravity.google.com`.

## CI/CD (GitHub Actions & GHCR)

The workflow at [docker-build.yml](.github/workflows/docker-build.yml) validates the shell scripts and `docker-compose.yml`, then builds a multi-architecture image (`linux/amd64`, `linux/arm64`) and publishes it to GitHub Container Registry (`ghcr.io/<owner>/<repo>`) using the built-in `GITHUB_TOKEN` (no extra secrets required).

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
- **SSH access**: If you want the agent to manage remote hosts or push Git repos, uncomment the read-only `./ssh:/root/.ssh:ro` mount in `docker-compose.yml` and place dedicated, least-privilege keys there.
