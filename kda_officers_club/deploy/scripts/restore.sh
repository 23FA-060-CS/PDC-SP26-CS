#!/usr/bin/env bash
# Restores an encrypted .kdabak backup. STOP the application first so no one
# is writing while the restore runs. Usage:
#   sudo deploy/scripts/restore.sh /srv/kda-cmis/backups/kda_cmis_YYYYmmdd_HHMMSS_auto.kdabak
set -euo pipefail
FILE="${1:?path to .kdabak file}"
systemctl stop kda-cmis.service
cd /opt/kda-cmis/app
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py restore_db "$FILE" "${@:2}"
systemctl start kda-cmis.service
echo "Restore finished and application restarted."
