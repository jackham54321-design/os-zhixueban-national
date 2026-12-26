FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app/backend

COPY README.md /app/README.md
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./

ENV PATH="/app/backend/.venv/bin:${PATH}"
EXPOSE 8000

CMD ["uvicorn", "os_agent_system.main:app", "--host", "0.0.0.0", "--port", "8000"]

