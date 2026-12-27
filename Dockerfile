FROM docker:27-cli AS docker-cli

FROM ubuntu:24.04

ARG TARGETARCH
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
    procps \
    python3 \
    ripgrep \
    tar \
    tmux \
    unzip \
    vim \
    && rm -rf /var/lib/apt/lists/*

# Install official ttyd static binary matching container architecture
RUN set -eux; \
    case "${TARGETARCH}" in \
        amd64) TTYD_ARCH="x86_64" ;; \
        arm64) TTYD_ARCH="aarch64" ;; \
        *) echo "Unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/tsl0922/ttyd/releases/download/${TTYD_VERSION}/ttyd.${TTYD_ARCH}" \
        -o /usr/local/bin/ttyd; \
    chmod +x /usr/local/bin/ttyd

# Copy docker CLI binary and plugins (includes docker compose)
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins

# Container runs as UID 0, which maps to the unprivileged host user on rootless Docker
RUN mkdir -p /workspace /root/.gemini/antigravity-cli

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY start-agent.sh /usr/local/bin/start-agent.sh
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/start-agent.sh

# Configure persistent tmux experience for the web terminal
RUN printf '%s\n' \
    'set -g mouse on' \
    'set -g default-terminal "tmux-256color"' \
    'set -g history-limit 50000' \
    'set -g status-right "homelab-agent | %H:%M"' \
    > /root/.tmux.conf

# Install Antigravity CLI
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash

ENV PATH="/root/.local/bin:${PATH}"
ENV TERM="xterm-256color"

RUN agy --version && docker --version && docker compose version

WORKDIR /workspace

EXPOSE 7681

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
