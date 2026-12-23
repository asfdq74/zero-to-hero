FROM python:3.12-slim

LABEL org.opencontainers.image.title="TextLab backend" \
      org.opencontainers.image.description="TextLab API and analysis worker"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WORKER_INPROCESS=false

RUN groupadd --system --gid 10001 textlab \
    && useradd --system --uid 10001 --gid textlab \
       --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin textlab

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN python -m pip install --disable-pip-version-check -r requirements.txt

COPY --chown=root:root backend/main.py ./main.py
COPY --chown=root:root backend/alembic.ini ./alembic.ini
COPY --chown=root:root backend/textlab ./textlab
COPY --chown=root:root backend/migrations ./migrations
COPY --chown=root:root backend/artifacts ./artifacts

USER 10001:10001

EXPOSE 8000
STOPSIGNAL SIGTERM

CMD ["fastapi", "run", "--host", "127.0.0.1", "--port", "8000"]
