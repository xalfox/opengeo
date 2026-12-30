FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates gettext-base postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL -o /usr/local/bin/supercronic https://github.com/aptible/supercronic/releases/download/v0.2.33/supercronic-linux-amd64 \
    && chmod +x /usr/local/bin/supercronic

WORKDIR /app

COPY pyproject.toml ./
COPY aeo ./aeo
COPY sql ./sql
COPY config ./config
COPY entrypoint.sh crontab ./

RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1
ENV CONFIG_DIR=/app/config

RUN chmod +x /app/entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
