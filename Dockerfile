FROM docker:27-cli AS docker-cli

FROM ubuntu:24.04

ARG TARGETARCH
ARG TTYD_VERSION=1.7.7
ARG AGENT_UID=1001
ARG AGENT_GID=1001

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

# Copy docker CLI binary only (daemon access goes through read-only docker-socket-proxy)
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

# Create non-root agent user (UID/GID 1001 avoids colliding with Ubuntu 24.04's built-in ubuntu:1000)
RUN groupadd --gid "${AGENT_GID}" agent \
    && useradd --uid "${AGENT_UID}" --gid "${AGENT_GID}" --create-home --home-dir /home/agent --shell /bin/bash agent \
    && mkdir -p /workspace /home/agent/.gemini/antigravity-cli \
    && chown -R agent:agent /workspace /home/agent

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY start-agent.sh /usr/local/bin/start-agent.sh
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/start-agent.sh

USER agent

# Configure persistent tmux experience for the web terminal
RUN printf '%s\n' \
    'set -g mouse on' \
    'set -g default-terminal "tmux-256color"' \
    'set -g history-limit 50000' \
    'set -g status-right "homelab-agent | %H:%M"' \
    > /home/agent/.tmux.conf

# Install Antigravity CLI as the non-root agent user
RUN curl -fsSL https://antigravity.google/cli/install.sh | bash

ENV PATH="/home/agent/.local/bin:${PATH}"
ENV TERM="xterm-256color"

RUN agy --version

WORKDIR /workspace

EXPOSE 7681

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
