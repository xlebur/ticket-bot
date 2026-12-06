#!/usr/bin/env bash
# Установка бота на сервер Ubuntu/Debian. Запуск на сервере:  bash /opt/ticket_bot/deploy/setup.sh
set -euo pipefail
APP=/opt/ticket_bot
cd "$APP"

apt-get update -y
apt-get install -y python3 python3-venv
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
timedatectl set-timezone Asia/Almaty || true   # чтобы даты в таблице были по местному времени

cp deploy/ticket-bot.service /etc/systemd/system/ticket-bot.service
systemctl daemon-reload
systemctl enable --now ticket-bot
systemctl restart ticket-bot
sleep 3
systemctl --no-pager status ticket-bot | head -n 15
echo
echo "Готово. Логи: journalctl -u ticket-bot -f"
