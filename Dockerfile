FROM docker:27-cli AS docker-cli
FROM ghcr.io/github/github-mcp-server:latest AS github-mcp

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    curl \
    dnsutils \
    git \
    iproute2 \
    iputils-ping \
    jq \
    less \
    libatomic1 \
    nano \
    netcat-openbsd \
    openssh-client \
    pipx \
    procps \
    python3 \
    python3-venv \
    ripgrep \
    tar \
    unzip \
    vim \
    && rm -rf /var/lib/apt/lists/*

# Copy docker CLI binary and plugins (includes docker compose)
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins

# Copy official GitHub MCP server binary
COPY --from=github-mcp /server/github-mcp-server /usr/local/bin/github-mcp-server

# Install mise (manages on-demand CLI binaries and runtimes)
RUN curl -fsSL https://mise.run | MISE_INSTALL_PATH=/usr/local/bin/mise sh

# Container runs as UID 0, which maps to the unprivileged host user on rootless Docker
RUN mkdir -p /workspace /root/.gemini/antigravity-cli /etc/mise /etc/homelab-agent/plugin

COPY mise.toml /etc/mise/config.toml
COPY settings.defaults.json /etc/homelab-agent/settings.defaults.json
COPY harness/ /etc/homelab-agent/plugin/
COPY merge-settings.py /usr/local/bin/merge-settings.py
COPY git-credential-env /usr/local/bin/git-credential-env
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY start-agent.sh /usr/local/bin/start-agent.sh
RUN chmod +x /usr/local/bin/merge-settings.py /usr/local/bin/git-credential-env /usr/local/bin/entrypoint.sh /usr/local/bin/start-agent.sh \
    && find /etc/homelab-agent/plugin -type f \( -name '*.sh' -o -name '*.py' \) -exec chmod +x {} +

# Configure bash environment to activate mise
RUN printf '\n%s\n' 'eval "$(mise activate bash)"' >> /root/.bashrc

# Install Antigravity CLI
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash

ENV PATH="/root/.local/share/mise/shims:/root/.local/bin:${PATH}"
ENV TERM="xterm-256color"
ENV MISE_YES=1
ENV SSL_CERT_FILE="/etc/ssl/certs/ca-certificates.crt"
ENV REQUESTS_CA_BUNDLE="/etc/ssl/certs/ca-certificates.crt"
ENV NODE_EXTRA_CA_CERTS="/etc/ssl/certs/ca-certificates.crt"
ENV UV_NATIVE_TLS="true"

RUN agy --version && mise --version && docker --version && docker compose version && github-mcp-server --version

WORKDIR /workspace

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
