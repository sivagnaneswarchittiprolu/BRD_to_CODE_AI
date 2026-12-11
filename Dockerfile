# Build the JSX checker separately so npm itself is not needed in the app image.
FROM node:22-bookworm-slim AS esbuild-deps
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/app \
    XDG_CACHE_HOME=/home/app/.cache

WORKDIR /app

# The app invokes Node.js for its esbuild JSX validation check.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home app \
    && mkdir -p /app/out /app/.chroma /app/.checkpoints /app/.memory /app/.ui_uploads /app/.auth \
    && mkdir -p /home/app/.cache \
    && chown -R app:app /app/out /app/.chroma /app/.checkpoints /app/.memory /app/.ui_uploads /app/.auth /home/app

COPY --from=esbuild-deps /usr/local/bin/node /usr/local/bin/node
COPY --from=esbuild-deps /build/node_modules ./node_modules

COPY requirements-container.txt ./
RUN python -m pip install --no-cache-dir --no-compile -r requirements-container.txt

COPY agents/ ./agents/
COPY data/ ./data/
COPY eval/eval_set.jsonl ./eval/eval_set.jsonl
COPY kb/ ./kb/
COPY web/ ./web/
COPY auth.py config.py entrypoint.py graph.py run.py schemas.py state.py ui_runner.py web_ui.py ./

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/status', timeout=3)" || exit 1

USER 10001:10001
ENTRYPOINT ["python", "entrypoint.py"]
CMD ["python", "web_ui.py", "--host", "0.0.0.0", "--port", "8080"]
