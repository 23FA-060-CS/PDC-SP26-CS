#!/usr/bin/env bash
# Creates an internal (self-signed) TLS certificate for the LAN server.
# Usage: deploy/scripts/make_cert.sh <server-ip> [hostname] [output-dir]
# Then install the .crt as a trusted root on the two office PCs so browsers
# show the padlock without warnings.
set -euo pipefail
IP="${1:?server IP address required, e.g. 192.168.1.10}"
HOST="${2:-kda-cmis.local}"
OUT="${3:-$(dirname "$0")/../certs}"
mkdir -p "$OUT"
openssl req -x509 -nodes -newkey rsa:3072 -days 1825 \
  -keyout "$OUT/kda-cmis.key" -out "$OUT/kda-cmis.crt" \
  -subj "/CN=$HOST/O=KDA Officers Club" \
  -addext "subjectAltName=IP:$IP,DNS:$HOST,DNS:localhost"
chmod 600 "$OUT/kda-cmis.key"
echo "Certificate written to $OUT (valid 5 years). Install kda-cmis.crt on each office PC as a trusted root."
