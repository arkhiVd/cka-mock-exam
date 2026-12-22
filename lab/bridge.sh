#!/bin/bash
# Host-side private bridge for nested guests. Run as root on the owned host.
# Usage: bridge.sh up|down
set -euo pipefail
test "$(id -u)" = 0
action="${1:-up}"
bridge=br0
cidr=10.42.0.0/24
gateway=10.42.0.1/24
iface=$(ip -4 route show default | awk '{print $5; exit}')
test -n "$iface"

ip link show "$bridge" >/dev/null 2>&1 || ip link add "$bridge" type bridge
ip link set "$bridge" up
ip addr replace "$gateway" dev "$bridge"
sysctl -qw net.ipv4.ip_forward=1

iptables -N LAB-FORWARD 2>/dev/null || true
iptables -F LAB-FORWARD
if [ "$action" = up ]; then
    iptables -A LAB-FORWARD -i "$bridge" -o "$iface" -j ACCEPT
    iptables -A LAB-FORWARD -i "$iface" -o "$bridge" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
    iptables -A LAB-FORWARD -j RETURN
    iptables -C FORWARD -j LAB-FORWARD 2>/dev/null || iptables -I FORWARD 1 -j LAB-FORWARD
    iptables -t nat -C POSTROUTING -s "$cidr" ! -d "$cidr" -o "$iface" -j MASQUERADE 2>/dev/null \
        || iptables -t nat -A POSTROUTING -s "$cidr" ! -d "$cidr" -o "$iface" -j MASQUERADE
elif [ "$action" = down ]; then
    # Keep the bridge for local SSH; remove guest internet egress.
    iptables -C FORWARD -j LAB-FORWARD 2>/dev/null && iptables -D FORWARD -j LAB-FORWARD
    iptables -t nat -D POSTROUTING -s "$cidr" ! -d "$cidr" -o "$iface" -j MASQUERADE 2>/dev/null || true
else
    echo "Usage: bridge.sh up|down" >&2
    exit 2
fi
