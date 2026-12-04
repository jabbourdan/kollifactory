# Kollifactory on an always-on machine: one container for one project.
#
# The image holds the tools. Your repository is cloned into the /work volume when the container
# first starts, and the factory in it (factory/bin/*) is what runs. No credential is built into the
# image: they all come from the environment at start (see .env.example and docs/deploy.md).
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git python3 tini \
 && mkdir -p -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh \
 && rm -rf /var/lib/apt/lists/*

# ---- Your project's toolchain ------------------------------------------------------------------
# Install here whatever factory/checks.sh needs to run: the language runtime, the package manager,
# system libraries. The checks must pass on your base branch inside this image, or the container
# refuses to start. For example, for a Node project:
#
#   RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
#    && rm -rf /var/lib/apt/lists/*
#
# ------------------------------------------------------------------------------------------------

COPY --chmod=755 entrypoint.sh /usr/local/bin/kollifactory-entrypoint

# Agents and your checks run the branch's code, so nothing here runs as root.
RUN useradd --create-home --shell /bin/bash factory \
 && mkdir -p /work /home/factory/.claude \
 && chown -R factory:factory /work /home/factory
USER factory
ENV HOME=/home/factory \
    PATH=/home/factory/.local/bin:$PATH \
    KOLLIFACTORY_WORK=/work \
    KOLLIFACTORY_TRACK_BASE=1

# Claude Code, which the runner starts once per agent.
RUN curl -fsSL https://claude.ai/install.sh | bash

WORKDIR /work
# /work: the clone, factory/jobs/ and the worktrees. /home/factory/.claude: the builders' conversations.
VOLUME ["/work", "/home/factory/.claude"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
  CMD curl -fsS http://127.0.0.1:8765/healthz || exit 1

ENTRYPOINT ["tini", "--", "kollifactory-entrypoint"]
