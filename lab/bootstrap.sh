#!/bin/bash
# Run only on an empty leased host after the operator verifies its ownership.
set -euo pipefail
test -c /dev/kvm
mountpoint -q /mnt
test -d /home/labadmin
export DEBIAN_FRONTEND=noninteractive
cloud-init status --wait >/dev/null || test "$?" = 2
apt-get -o Acquire::Retries=3 -q update
apt-get -o Acquire::Retries=3 install -qy --no-install-recommends qemu-system-x86 qemu-utils cloud-image-utils docker.io python3-venv curl ca-certificates
install -d -m 700 -o labadmin -g labadmin /mnt/practice
usermod -aG kvm,docker labadmin
cd /mnt/practice
url=https://cloud-images.ubuntu.com/noble/current
curl -fSsL --retry 3 "$url/SHA256SUMS" -o sums
curl -fSsL --retry 3 "$url/noble-server-cloudimg-amd64.img" -o noble-server-cloudimg-amd64.img
grep -E ' [ *]noble-server-cloudimg-amd64.img$' sums | sha256sum --check
chmod 444 noble-server-cloudimg-amd64.img
