FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
# uv must understand uv.lock (revision 3, uv >= 0.8); --frozen everywhere so the image
# installs exactly the tested lock and never re-resolves.
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --no-install-project --frozen
COPY packages ./packages
COPY apps/api ./apps/api
COPY corpus ./corpus
RUN uv sync --no-dev --frozen
RUN useradd --uid 10001 app && chown -R app /app
USER app
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "ghidha_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
