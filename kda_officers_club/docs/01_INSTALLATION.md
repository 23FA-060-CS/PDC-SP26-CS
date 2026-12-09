# Installation Guide

This guide installs the CMIS on the **office server**, the machine that holds the database. The
other office computers need only a modern browser (Chrome, Edge or Firefox).

Two supported methods:

* **A. Bare-metal Ubuntu** (recommended): systemd + Gunicorn + nginx + PostgreSQL 16.
* **B. Docker Compose**: the same components in containers.

## Server requirements

| Item | Minimum | Recommended |
|---|---|---|
| OS | Ubuntu Server 22.04 LTS | Ubuntu Server 24.04 LTS |
| CPU / RAM | 2 cores / 4 GB | 4 cores / 8 GB |
| Disk | 40 GB SSD | 100 GB SSD, plus a **second disk or NAS** for mirror backups |
| Network | Static LAN IP (for example 192.168.1.10) | UPS-protected switch and server |

---

## A. Bare-metal Ubuntu

### 1. Copy the project to the server

Copy the `kda_officers_club` folder to the server (USB drive or `scp`), for example to `~/kda_officers_club`.

### 2. Create the configuration file

```bash
cd ~/kda_officers_club
cp .env.example .env
nano .env
```

Set at least:

* `DJANGO_SECRET_KEY`. Generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`.
* `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`: the server IP or hostname.
* `POSTGRES_PASSWORD`: a strong password, which the installer uses to create the database role.
* `ALLOWED_CLIENT_NETWORKS`: the IPs of the authorised office PCs (for example `192.168.1.21/32,192.168.1.22/32`).
* `BACKUP_PASSPHRASE`: a long passphrase. **Write it down and store it in the club safe.**
* `BACKUP_MIRROR_DIR`: the mount point of the second disk or NAS.

### 3. Run the installer

```bash
sudo deploy/scripts/install_ubuntu.sh
```

The installer:

1. Installs PostgreSQL, nginx, Python and OpenSSL.
2. Creates the `kda` system user.
3. Creates the database role and database, and enables the `btree_gist` extension.
4. Creates a Python virtual environment in `/opt/kda-cmis/venv` and installs `requirements.txt`.
5. Runs `migrate`, `setup_system` and `collectstatic`.
6. Generates an internal TLS certificate (`/etc/kda-cmis/certs/`).
7. Installs and starts the `kda-cmis` service, the nginx site and the daily timer (02:15).

### 4. Create the first administrator

```bash
cd /opt/kda-cmis/app
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py createsuperuser
```

### 5. Firewall

```bash
sudo deploy/scripts/firewall.sh 192.168.1.21 192.168.1.22
```

Only the two office PCs can reach HTTPS. PostgreSQL (5432) is never reachable from the network.

### 6. Trust the certificate on the office PCs

Copy `/etc/kda-cmis/certs/kda-cmis.crt` to each office PC and install it under
**Trusted Root Certification Authorities**. On Windows: double-click the file, choose *Install
Certificate*, then *Local Machine*, then *Trusted Root Certification Authorities*. Then open
`https://192.168.1.10` (your server IP) and bookmark it.

### 7. First-time configuration

Sign in as the administrator and follow *First-time setup* in the [Administrator Manual](05_ADMIN_MANUAL.md).

### Updating to a new version

```bash
sudo deploy/scripts/backup_now.sh             # always back up first
sudo deploy/scripts/install_ubuntu.sh          # re-copies code, migrates, restarts
```

---

## B. Docker Compose

```bash
cp .env.example .env      # edit as above; POSTGRES_HOST is overridden to "db" automatically
deploy/scripts/make_cert.sh 192.168.1.10 kda-cmis.local deploy/certs
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

* PostgreSQL runs on an **internal Docker network** and has no published port.
* Backups are written to `./backups` on the host. Set `BACKUP_HOST_DIR` or `BACKUP_MIRROR_HOST_DIR` in
  the environment to use other disks.
* The `scheduler` container runs the daily tasks at 02:15 (Asia/Karachi).
* Apply the host firewall (`deploy/scripts/firewall.sh`) as well. Docker-published ports bypass some
  UFW rules, so also restrict access in `deploy/nginx/kda_cmis_docker.conf` (see the commented `allow` / `deny` lines).

> Test status: the Compose file validates (`docker compose config`). The image build could not be run
> in the development sandbox because its network blocks Debian mirrors. The same components were tested
> directly (Gunicorn + nginx + PostgreSQL 16). See [07_TESTING.md](07_TESTING.md).

---

## Development setup

```bash
sudo apt install postgresql postgresql-contrib python3-venv
sudo -u postgres psql -c "CREATE ROLE kda_app LOGIN CREATEDB PASSWORD 'devpass'"
sudo -u postgres psql -c "CREATE DATABASE kda_cmis OWNER kda_app"
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env   # DJANGO_DEBUG=1, POSTGRES_PASSWORD=devpass, USE_HTTPS=0, USE_X_ACCEL_REDIRECT=0, ALLOWED_CLIENT_NETWORKS=
python manage.py migrate && python manage.py setup_system && python manage.py createsuperuser
python manage.py runserver
```

`CREATEDB` is needed only so that the test suite can create its test database.
