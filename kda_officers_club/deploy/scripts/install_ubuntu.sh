#!/usr/bin/env bash
# Bare-metal installation on Ubuntu 22.04/24.04 (run as root from the project folder).
# Installs PostgreSQL 16, nginx, Python venv, systemd services and the daily timer.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
APP=/opt/kda-cmis/app
apt-get update
apt-get install -y python3 python3-venv python3-pip nginx postgresql postgresql-contrib openssl rsync
id kda >/dev/null 2>&1 || useradd --system --create-home --home-dir /opt/kda-cmis --shell /usr/sbin/nologin kda
install -d -o kda -g kda /opt/kda-cmis /srv/kda-cmis/media /srv/kda-cmis/staticfiles /srv/kda-cmis/backups /var/log/kda-cmis
rsync -a --delete --exclude .env --exclude media --exclude backups --exclude staticfiles "$SRC/" "$APP/"
[ -f "$SRC/.env" ] && install -m 600 -o kda -g kda "$SRC/.env" "$APP/.env"
[ -f "$APP/.env" ] || { echo "Create $APP/.env from .env.example first"; exit 1; }
set -a; . "$APP/.env"; set +a
# Database and role (password from .env); btree_gist is required for booking overlap protection
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='$POSTGRES_USER'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE ROLE $POSTGRES_USER LOGIN PASSWORD '$POSTGRES_PASSWORD'"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='$POSTGRES_DB'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE DATABASE $POSTGRES_DB OWNER $POSTGRES_USER"
sudo -u postgres psql -d "$POSTGRES_DB" -c "CREATE EXTENSION IF NOT EXISTS btree_gist"
chown -R kda:kda /opt/kda-cmis
sudo -u kda python3 -m venv /opt/kda-cmis/venv
sudo -u kda /opt/kda-cmis/venv/bin/pip install -r "$APP/requirements.txt"
cd "$APP"
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py migrate --noinput
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py setup_system
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py collectstatic --noinput -v0
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py check --deploy || true
cp deploy/systemd/kda-cmis.service deploy/systemd/kda-cmis-daily.service deploy/systemd/kda-cmis-daily.timer /etc/systemd/system/
install -d /etc/kda-cmis/certs
[ -f /etc/kda-cmis/certs/kda-cmis.crt ] || deploy/scripts/make_cert.sh "$(hostname -I | awk '{print $1}')" kda-cmis.local /etc/kda-cmis/certs
cp deploy/nginx/kda_cmis.conf /etc/nginx/sites-available/kda_cmis
ln -sf /etc/nginx/sites-available/kda_cmis /etc/nginx/sites-enabled/kda_cmis
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl daemon-reload
systemctl enable --now kda-cmis.service kda-cmis-daily.timer
systemctl reload nginx
echo "Installed. Create the first administrator with:"
echo "  cd $APP && sudo -u kda /opt/kda-cmis/venv/bin/python manage.py createsuperuser"
