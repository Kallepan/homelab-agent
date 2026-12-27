# Homelab Agent (`agy`) Container

Runs Google Antigravity CLI (`agy`) persistently inside a Docker container behind Traefik at `https://agy.infra.home.arpa`, with read-only Docker monitoring access for troubleshooting services and a mounted workspace for managing homelab configs.

## Architecture

- **`ttyd` + `tmux` + `agy` (port `7681`)**: Served over HTTPS/WebSockets via Traefik.
  - Why not `agy --hub` behind Traefik? `agy --hub` binds strictly to `127.0.0.1` and enforces localhost `Host`/`Origin` validation plus a per-launch `#t=<token>` hash, which causes `401`/`403` errors when accessed through an external hostname like `agy.infra.home.arpa`.
  - Wrapping `agy` in a detached `tmux` session keeps the agent alive 24/7 even when you close the browser tab.
- **Read-only Docker access (`docker-proxy`)**: Never mounts `/var/run/docker.sock` directly into the agent container. Instead, the `agent` container talks to `tecnativa/docker-socket-proxy` over an isolated `internal: true` network (`agent-internal`) with `POST=0`.

## Quickstart

1. Copy the environment template and update values:
   ```bash
   cp .env.example .env
   ```
   Set a strong `TTYD_CREDENTIAL` (`username:password`) and point `HOMELAB_CONFIGS_PATH` at the host directory containing your homelab configs / GitOps repo.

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

Credentials, `settings.json`, and conversation history are persisted in the `agy_data` Docker volume (`/home/agent/.gemini`), so logins survive container restarts and rebuilds.

> **Default settings**: On first boot, `entrypoint.sh` creates `/home/agent/.gemini/antigravity-cli/settings.json` with `{"agentMode": "auto"}` if it does not already exist. Existing files are never overwritten.

## Useful Commands & Shortcuts

- **Check Docker monitoring (read-only)**: Inside the agent terminal or via `agy`, run `docker ps`, `docker logs <container>`, `docker inspect <container>`, or `docker events`. Write commands (restart/stop/exec/rm) are blocked by `POST=0`.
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
- **Keep `/var/run/docker.sock` out of `agent`**: The socket is mounted read-only only inside `docker-proxy`, which enforces `POST=0`, `EXEC=0`, `BUILD=0`, `SWARM=0`, `VOLUMES=0`, and `ALLOW_RESTARTS=0`.
- **`CONTAINERS=1` caveat**: With `tecnativa/docker-socket-proxy`, enabling `CONTAINERS=1` allows `GET /containers/{id}/json` (`docker inspect`), which exposes other containers' plain-text environment variables (including secrets/API keys) and allows reading container archives. Treat this container as a privileged ops tool and keep access strictly locked down.
- **File permissions**: The `agent` user runs as UID/GID `1001` (to avoid colliding with Ubuntu 24.04's built-in `ubuntu` user at UID `1000`). Ensure your mounted `HOMELAB_CONFIGS_PATH` is writable by UID/GID `1001`, or override `AGENT_UID`/`AGENT_GID` build args if needed.
- **SSH access**: If you want the agent to manage remote hosts or push Git repos, uncomment the read-only `./ssh:/home/agent/.ssh:ro` mount in `docker-compose.yml` and place dedicated, least-privilege keys there.
