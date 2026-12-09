#!/usr/bin/env bash
# Creates and verifies an encrypted backup immediately (bare-metal install).
set -euo pipefail
cd /opt/kda-cmis/app
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py backup_db "$@"
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py verify_backups
