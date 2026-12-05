#!/bin/sh
# Rode no servidor de tempo, a partir desta pasta: sudo sh install.sh
# Para remover: sudo sh install.sh remover
set -eu
cd "$(dirname "$0")"
if [ "${1:-}" = "remover" ]; then
    systemctl disable --now matrixui-status.timer
    rm -f /etc/systemd/system/matrixui-status.service /etc/systemd/system/matrixui-status.timer
    rm -f /var/www/html/matrixui
    rm -rf /usr/local/lib/matrixui /run/matrixui
    systemctl daemon-reload
    exit 0
fi
if [ -e /var/www/html/matrixui ] && [ ! -L /var/www/html/matrixui ]; then
    echo "/var/www/html/matrixui ja existe e nao e um link; nada foi feito." >&2
    exit 1
fi
install -D -m 0755 kronos_status.py /usr/local/lib/matrixui/kronos_status.py
install -m 0644 matrixui-status.service matrixui-status.timer /etc/systemd/system/
ln -sfn /run/matrixui /var/www/html/matrixui   # em RAM: sem escrita no cartao SD
systemctl daemon-reload
systemctl enable --now matrixui-status.timer
systemctl start matrixui-status.service
