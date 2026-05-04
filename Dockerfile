FROM python:3.12-slim-bookworm

ARG SIMPPLR_TOKEN

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    git \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

COPY ./src/ ./src
COPY master_config.yaml pyproject.toml uv.lock ./

RUN python3 -m venv /app/.venv --system-site-packages
ENV PATH="/app/.venv/bin:${PATH}"

RUN git config --global url."https://${SIMPPLR_TOKEN}@github.com/".insteadOf "https://github.com/" && \
    uv sync --frozen --no-cache --no-dev

EXPOSE 5000

RUN mkdir -p \
    /app/.local \
    /app/.cache \
    /app/.config && \
    chmod -R 777 /app/.local /app/.cache /app/.config

ENV HOME=/app
ENV XDG_DATA_HOME=/app/.local/share
ENV XDG_CACHE_HOME=/app/.cache
ENV XDG_CONFIG_HOME=/app/.config
ENV TMPDIR=/tmp
ENV TMP=/tmp
ENV TEMP=/tmp

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "5000"]
