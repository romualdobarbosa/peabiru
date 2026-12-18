# Collector image: `peabiru collect` with the dependencies pinned by uv.lock.
# Multi-stage, as in https://docs.astral.sh/uv/guides/integration/docker/:
# uv builds the environment and stays out of the final image.

FROM python:3.12-slim-trixie AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.24 /uv /bin/
# Both stages use the interpreter of the base image. The preference overrides
# `only-managed` from pyproject.toml, meant for development.
ENV UV_PYTHON_DOWNLOADS=0 \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1
WORKDIR /app
# Dependencies first: this layer only changes with pyproject.toml or uv.lock.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable

FROM python:3.12-slim-trixie
RUN groupadd --system --gid 999 peabiru \
 && useradd --system --gid 999 --uid 999 --no-create-home peabiru
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
USER peabiru
# The collector looks for data/raw/gtfs/<date>.zip from here.
WORKDIR /app
ENTRYPOINT ["peabiru"]
CMD ["--help"]
