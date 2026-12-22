#!/bin/bash
set -euo pipefail
ssh-keygen -A >/dev/null
install -d -m700 -o candidate -g candidate /home/candidate/.ssh
install -m600 -o candidate -g candidate /access.pub /home/candidate/.ssh/authorized_keys
exec /usr/sbin/sshd -D -e -o PermitRootLogin=no -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o AllowUsers=candidate -o DisableForwarding=yes
