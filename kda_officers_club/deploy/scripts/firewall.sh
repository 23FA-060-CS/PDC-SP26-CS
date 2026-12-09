#!/usr/bin/env bash
# UFW rules for the CMIS server: only the two authorised office PCs may reach
# HTTPS; PostgreSQL is never reachable from the network; SSH only from the
# admin PC. Usage: sudo deploy/scripts/firewall.sh 192.168.1.21 192.168.1.22 [admin-ip]
set -euo pipefail
PC1="${1:?IP of office PC 1}"; PC2="${2:?IP of office PC 2}"; ADMIN="${3:-$PC1}"
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
for ip in "$PC1" "$PC2"; do
  ufw allow from "$ip" to any port 443 proto tcp comment "CMIS HTTPS"
  ufw allow from "$ip" to any port 80 proto tcp comment "CMIS HTTP->HTTPS redirect"
done
ufw allow from "$ADMIN" to any port 22 proto tcp comment "SSH admin"
ufw deny 5432/tcp comment "PostgreSQL never exposed"
ufw --force enable
ufw status verbose
