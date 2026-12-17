# A caixa da national-team: um computador descartável onde a equipe faz uma tarefa.
# Monte com `equipe configurar` (ou: docker build -t national-team:<versão> -f docker/Dockerfile .).
# Nenhum segredo entra na imagem: eles chegam na hora de rodar, pelo ~/.equipe/segredos.env.
FROM node:20-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DISABLE_AUTOUPDATER=1 \
    EQUIPE_NA_CAIXA=1

# git e gh (clonar, push e PRs)
RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh \
 && rm -rf /var/lib/apt/lists/*

# O navegador da Ohara e do Soares: o Playwright MCP e o Chromium na versão que ele espera
RUN npm install -g @playwright/mcp@0.0.87 \
 && npx -y playwright@1.66.0-alpha-2026-12-10 install --with-deps chromium \
 && chmod -R a+rX /ms-playwright

# Claude Code, na mesma versão em todas as caixas
ARG CLAUDE_CODE_VERSION=2.1.349
RUN curl -fsSL https://claude.ai/install.sh | HOME=/opt/claude bash -s ${CLAUDE_CODE_VERSION} \
 && ln -s /opt/claude/.local/bin/claude /usr/local/bin/claude \
 && chmod -R a+rX /opt/claude

# O motor da equipe, com as dependências já instaladas
COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /opt/national-team/
RUN cd /opt/national-team && UV_PROJECT_ENVIRONMENT=/opt/national-team/.venv uv sync --frozen --no-install-project \
 && chmod -R a+rX /opt/national-team
COPY .claude-plugin /opt/national-team/.claude-plugin
COPY equipe /opt/national-team/equipe
RUN printf '#!/bin/sh\nexec env PYTHONPATH=/opt/national-team /opt/national-team/.venv/bin/python -m equipe "$@"\n' > /usr/local/bin/equipe \
 && chmod a+rx /usr/local/bin/equipe

WORKDIR /caixa
