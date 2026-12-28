#!/bin/sh
# Uso: saida.sh <host do modelo> | saida.sh abrir
set -eu
cadeia=ARTEX-SAIDA

# Resolve antes de mexer nas regras: se falhar, nada muda.
ips=""
if [ "$1" != abrir ]; then
  ips=$(getent ahostsv4 "$1" | awk '{print $1}' | sort -u)
  [ -n "$ips" ] || { echo "não resolvi $1" >&2; exit 1; }
fi

iptables -N "$cadeia" 2>/dev/null || true
iptables -C DOCKER-USER -j "$cadeia" 2>/dev/null || iptables -I DOCKER-USER -j "$cadeia"
iptables -F "$cadeia"
[ "$1" != abrir ] || exit 0

iptables -A "$cadeia" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
for ip in $ips; do
  iptables -A "$cadeia" -o eth0 -d "$ip" -p tcp --dport 443 -j RETURN
done
for dns in 9.9.9.9 149.112.112.112 1.1.1.1 1.0.0.1; do
  iptables -A "$cadeia" -o eth0 -d "$dns" -p udp --dport 53 -j RETURN
  iptables -A "$cadeia" -o eth0 -d "$dns" -p tcp --dport 53 -j RETURN
done
iptables -A "$cadeia" -o eth0 -j DROP
iptables -A "$cadeia" -o tailscale0 -j DROP
