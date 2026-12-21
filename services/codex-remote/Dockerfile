FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap ca-certificates git openssh-client ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @openai/codex@0.177.1 && codex remote-control pair --help
RUN npm install --prefix /opt --ignore-scripts --no-audit --no-fund ws@8.23.4
COPY king.mjs /opt/king.mjs
USER node
WORKDIR /workspace
CMD ["sh", "-ec", "until codex login status >/dev/null 2>&1; do sleep 5; done; codex remote-control start; node /opt/king.mjs & reporter=$!; trap 'codex remote-control stop; exit 0' TERM INT; while kill -0 $reporter && codex app-server daemon version >/dev/null; do sleep 5 & wait $!; done; exit 1"]
