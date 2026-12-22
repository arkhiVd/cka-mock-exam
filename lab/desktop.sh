#!/bin/bash
# Adapted from CK-X remote-desktop/vnc_startup.sh. See LICENSE and upstream notices.
set -euo pipefail
umask 077
mkdir -p "$HOME/.ssh" "$HOME/.config/xfce4/xfconf/xfce-perchannel-xml" "$HOME/Desktop"
install -m600 /access "$HOME/.ssh/id_ed25519"
install -m600 /hosts "$HOME/.ssh/known_hosts"
if [ -f /ssh_config ]; then
    install -m600 /ssh_config "$HOME/.ssh/config"
fi
cp /etc/xdg/xfce4/panel/default.xml "$HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml"
export XDG_RUNTIME_DIR=/tmp/xdg
install -d -m700 "$XDG_RUNTIME_DIR"
Xtigervnc :1 -localhost -SecurityTypes None -geometry 1366x768 -depth 24 -AlwaysShared -AcceptCutText=0 -SendCutText=0 &
for _ in {1..60}; do
  if xdpyinfo >/dev/null 2>&1; then break; fi
  sleep .2
done
xdpyinfo >/dev/null
dbus-launch --exit-with-session startxfce4 &
(sleep 3; xfce4-terminal --disable-server --geometry=100x28) &
exec websockify --web=/usr/share/novnc 6901 127.0.0.1:5901
