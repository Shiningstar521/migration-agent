FROM python:3.12.15-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/

WORKDIR /opt/runner
COPY benchmarks/pydantic-v2/environments/target/pyproject.toml ./pyproject.toml
COPY benchmarks/pydantic-v2/environments/target/uv.lock ./uv.lock

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/runner/.venv/bin:${PATH}"

RUN uv sync --locked --no-dev --no-install-project --python /usr/local/bin/python \
    && python -c "import pydantic, pytest; assert pydantic.__version__ == '2.10.6'; assert pytest.__version__ == '9.2.0'"

USER 65534:65534
WORKDIR /workspace
