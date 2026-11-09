FROM python:3.12-slim

# Fresh tzdata matters: Alberta moved to permanent UTC-6 in Nov 2026.
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock* README.md ./
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./

RUN uv sync --no-dev --frozen || uv sync --no-dev
ENV PATH="/app/.venv/bin:$PATH"

CMD ["yyc-transit-mcp", "--transport", "streamable-http", "--host", "0.0.0.0"]
