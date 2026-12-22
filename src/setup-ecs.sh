#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update
sudo apt-get install -y python3 curl jq sqlite3
sudo useradd --system --no-create-home --shell /usr/sbin/nologin nova-shop
sudo install -d -o nova-shop -g nova-shop /opt/nova-shop/data
sudo install -m 0644 backend.py /opt/nova-shop/backend.py
sudo install -m 0644 nova-shop.service /etc/systemd/system/nova-shop.service
sudo systemctl daemon-reload
sudo systemctl enable --now nova-shop
sudo systemctl status nova-shop --no-pager
sudo ss -ltnp | grep ':8080'
curl -sS http://127.0.0.1:8080/health | jq
