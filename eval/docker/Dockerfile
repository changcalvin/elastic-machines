# The pinned Claude Code, installed once. run.py builds this, copies the binary into the em-claude-<version>
# volume, and mounts that read-only into each task's own SWE-bench image. A copy baked into every task's
# image cost 565 MB each, about 37 GB for the eval, which didn't fit next to the SWE-bench images.
#
# Each run still gets a fresh user with an empty home: no settings, memory, CLAUDE.md, hooks or plugins.
FROM --platform=linux/amd64 ubuntu:22.04

# Pinned so every run uses the same Claude Code. Bump it only between phases, and write it down in eval.md.
ARG CLAUDE_VERSION=2.1.334

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL https://claude.ai/install.sh | bash -s ${CLAUDE_VERSION} \
 && mkdir -p /opt/claude && cp -L /root/.local/bin/claude /opt/claude/claude \
 && /opt/claude/claude --version
