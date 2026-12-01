FROM ghcr.io/astral-sh/uv:0.13.10 AS uv
FROM python:3.14-slim

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

COPY manage.py ./
COPY planner/ planner/
COPY data/ data/
COPY scripts/start-app.sh scripts/
RUN useradd --create-home spotter && mkdir -p .cache && chown spotter .cache
USER spotter
RUN python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["sh", "scripts/start-app.sh"]
