# The agent's container: a task's environment plus a fresh Claude Code, and nothing of anyone's own config.
#
#   docker build --platform linux/amd64 -f eval/docker/Dockerfile \
#     --build-arg BASE=swebench/sweb.eval.x86_64.astropy_1776_astropy-12907:latest -t em-agent:<task> eval/docker
#
# run.py builds this for you, once per task. BASE is the SWE-bench instance image (repo at /testbed, at the
# task's base commit, with the hidden tests NOT applied) or, for our own tasks, the image named in tasks.json.
ARG BASE
FROM ${BASE}

# Pinned so every run uses the same Claude Code. Bump it only between phases, and write it down in eval.md.
ARG CLAUDE_VERSION=2.1.334

USER root
RUN (command -v curl >/dev/null || (apt-get update && apt-get install -y --no-install-recommends curl ca-certificates)) \
 && useradd --create-home --shell /bin/bash agent \
 && mkdir -p /testbed && chown -R agent:agent /testbed

USER agent
# A brand-new home: no settings, memory, CLAUDE.md, hooks or plugins. Auto-updates off so the version stays pinned.
ENV HOME=/home/agent \
    DISABLE_AUTOUPDATER=1 \
    PATH=/home/agent/.local/bin:/opt/miniconda3/envs/testbed/bin:/opt/miniconda3/bin:${PATH}
RUN curl -fsSL https://claude.ai/install.sh | bash -s ${CLAUDE_VERSION} \
 && claude --version \
 && git config --global user.email agent@eval.invalid && git config --global user.name agent \
 && git config --global --add safe.directory /testbed

WORKDIR /testbed
CMD ["sleep", "infinity"]
