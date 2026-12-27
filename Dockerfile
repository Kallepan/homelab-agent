FROM docker:27-cli AS docker-cli

FROM ubuntu:24.04

ARG TTYD_VERSION=1.7.7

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
    nano \
    netcat-openbsd \
    openssh-client \
    pipx \
    procps \
    python3 \
    python3-venv \
    ripgrep \
    tar \
    tmux \
    unzip \
    vim \
    && rm -rf /var/lib/apt/lists/*

# Install official ttyd static binary (amd64)
RUN curl -fsSL "https://github.com/tsl0922/ttyd/releases/download/${TTYD_VERSION}/ttyd.x86_64" \
        -o /usr/local/bin/ttyd \
    && chmod +x /usr/local/bin/ttyd

# Copy docker CLI binary and plugins (includes docker compose)
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins

# Install mise (manages on-demand CLI binaries and runtimes)
RUN curl -fsSL https://mise.run | MISE_INSTALL_PATH=/usr/local/bin/mise sh

# Container runs as UID 0, which maps to the unprivileged host user on rootless Docker
RUN mkdir -p /workspace /root/.gemini/antigravity-cli /etc/mise

COPY mise.toml /etc/mise/config.toml
COPY git-credential-env /usr/local/bin/git-credential-env
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY start-agent.sh /usr/local/bin/start-agent.sh
RUN chmod +x /usr/local/bin/git-credential-env /usr/local/bin/entrypoint.sh /usr/local/bin/start-agent.sh

# Configure persistent tmux and bash environment
RUN printf '%s\n' \
    'set -g mouse on' \
    'set -g default-terminal "tmux-256color"' \
    'set -g history-limit 50000' \
    'set -g status-right "homelab-agent | %H:%M"' \
    > /root/.tmux.conf \
    && printf '\n%s\n' 'eval "$(mise activate bash)"' >> /root/.bashrc

# Install Antigravity CLI
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash

ENV PATH="/root/.local/share/mise/shims:/root/.local/bin:${PATH}"
ENV TERM="xterm-256color"
ENV MISE_YES=1

RUN agy --version && mise --version && docker --version && docker compose version

WORKDIR /workspace

EXPOSE 7681

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
