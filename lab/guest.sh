#!/bin/bash
# Run as the unprivileged operator on an owned, disposable host only.
# Usage: guest.sh SLOT [user|bridge]
set -euo pipefail
umask 077
cd /mnt/practice
test -w /dev/kvm
test "$(id -u)" -ne 0
[[ "$1" =~ ^[1-9]$ ]]
mode="${2:-user}"
[[ "$mode" =~ ^(user|bridge)$ ]]
slot="$1"
machine="room$slot"
port=$((22200+slot))
ip=127.0.0.1
mac="52:54:00:00:00:0$slot"
if [ "$mode" = bridge ]; then
    ip="10.42.0.1$slot"
    port=22
    sudo -n test -d /sys/class/net/br0
fi
test ! -e "$machine"
if [ ! -f access ]; then
    ssh-keygen -q -t ed25519 -N '' -C access -f access
fi
mkdir "$machine"
cd "$machine"
if [ "$mode" = bridge ]; then
    sudo -n ip link del "tap$slot" 2>/dev/null || true
    sudo -n ip tuntap add dev "tap$slot" mode tap user labadmin
    sudo -n ip link set "tap$slot" master br0 up
fi
printf 'instance-id: %s\nlocal-hostname: %s\n' "$machine" "$machine" >meta
cat >user <<CONFIG
#cloud-config
ssh_pwauth: false
users:
  - name: labworker
    groups: [sudo]
    shell: /bin/bash
    lock_passwd: true
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
      - $(cat /mnt/practice/access.pub)
CONFIG
cat >network <<CONFIG
version: 2
ethernets:
  lan0:
    match:
      macaddress: "$mac"
    set-name: lan0
    dhcp4: false
    addresses: [$ip/24]
    routes:
      - to: default
        via: 10.42.0.1
    nameservers:
      addresses: [1.1.1.1, 8.8.8.8]
CONFIG
if [ "$mode" = bridge ]; then
    cloud-localds -N network seed.img user meta
else
    cloud-localds seed.img user meta
fi
qemu-img create -q -f qcow2 -F qcow2 -b /mnt/practice/noble-server-cloudimg-amd64.img disk.img 18G
if [ "$mode" = bridge ]; then
    net=(-netdev "tap,id=lan,ifname=tap$slot,script=no,downscript=no"
         -device "virtio-net-pci,netdev=lan,mac=$mac")
else
    net=(-netdev "user,id=lan,hostfwd=tcp:127.0.0.1:$port-:22"
         -device "virtio-net-pci,netdev=lan")
fi
qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 4096 -nodefaults -display none \
    -drive file=disk.img,format=qcow2,if=virtio \
    -drive file=seed.img,format=raw,if=virtio,readonly=on \
    "${net[@]}" -serial file:boot.log -pidfile qemu.pid -daemonize
printf '%s\n' "$ip" >host
printf '%s\n' "$port" >port
cat >connect <<'SCRIPT'
#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec ssh -T -p "$(cat port)" -i /mnt/practice/access -o ConnectTimeout=5 -o BatchMode=yes \
    -o HashKnownHosts=no -o UserKnownHostsFile=/mnt/practice/known_hosts \
    -o StrictHostKeyChecking=accept-new labworker@"$(cat host)" "$@"
SCRIPT
chmod 700 connect
for _ in {1..90}; do
    kill -0 "$(cat qemu.pid)"
    if ./connect 'test -f /var/lib/cloud/instance/boot-finished && test -w /tmp && sudo -n true' 2>/dev/null; then
        exit 0
    fi
    sleep 3
done
exit 1
