# KDA Officers Club CMIS - application image (Django + Gunicorn)
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DJANGO_STATIC_ROOT=/srv/kda-cmis/staticfiles DJANGO_MEDIA_ROOT=/srv/kda-cmis/media \
    BACKUP_DIR=/srv/kda-cmis/backups PG_BIN_DIR=/usr/lib/postgresql/16/bin

# PostgreSQL 16 client tools (pg_dump / pg_restore must match the server major version)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
 && apt-get purge -y curl gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

RUN useradd --system --create-home --home-dir /home/kda kda
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=kda:kda . .
RUN install -d -o kda -g kda /srv/kda-cmis/media /srv/kda-cmis/staticfiles /srv/kda-cmis/backups \
 && chmod +x deploy/docker/entrypoint.sh

USER kda
EXPOSE 8000
ENTRYPOINT ["deploy/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "120", \
     "--access-logfile", "-", "--forwarded-allow-ips", "*"]
