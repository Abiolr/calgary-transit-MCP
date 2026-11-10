FROM python:3.12-slim

# Fresh tzdata matters: Alberta moved to permanent UTC-6 in Nov 2026.
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
# alembic.ini lets `alembic upgrade head` work in the image; `yyc-transit-migrate` doesn't need it.
COPY alembic.ini ./

# --frozen: fail the build if uv.lock is out of date instead of resolving something new.
RUN uv sync --no-dev --frozen
ENV PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home --uid 1000 transit
USER transit

CMD ["yyc-transit-mcp", "--transport", "streamable-http", "--host", "0.0.0.0"]
