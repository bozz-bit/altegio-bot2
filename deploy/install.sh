#!/usr/bin/env bash
# Установка бота Altegio на сервер Ubuntu (Oracle Cloud, Google Cloud и др.).
# Запуск:  sudo bash install.sh altegio-bot.tar.gz
# Повторный запуск с новым архивом обновляет только код: база и .env на сервере остаются.
# Заменить их архивными (с резервной копией data/):  sudo bash install.sh altegio-bot.tar.gz --replace-data
set -euo pipefail

ARCHIVE="${1:-}"
REPLACE_DATA="${2:-}"
APP_USER=altegio
APP_DIR=/opt/altegio-bot
SERVICE=altegio-bot
PY_VERSION=3.14

if [[ $EUID -ne 0 ]]; then echo "Запустите через sudo: sudo bash install.sh altegio-bot.tar.gz"; exit 1; fi
if [[ -z "$ARCHIVE" || ! -f "$ARCHIVE" ]]; then echo "Не найден архив: '$ARCHIVE'"; exit 1; fi
ARCHIVE="$(readlink -f "$ARCHIVE")"

echo "== 1/6 Системные пакеты"
apt-get update -y
apt-get install -y curl ca-certificates tar sqlite3 tzdata

echo "== 2/6 Пользователь $APP_USER и папка $APP_DIR"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /bin/bash "$APP_USER"
mkdir -p "$APP_DIR"

FIRST_INSTALL=0
[[ -f "$APP_DIR/.env" ]] || FIRST_INSTALL=1
if systemctl is-active --quiet "$SERVICE"; then
  echo "   Останавливаю работающий бот"
  systemctl stop "$SERVICE"
fi

echo "== 3/6 Распаковка кода"
TMP="$(mktemp -d)"
tar --warning=no-unknown-keyword --no-same-owner -xzf "$ARCHIVE" -C "$TMP"
if [[ ! -f "$TMP/bot.py" ]]; then echo "В архиве нет bot.py: это не архив бота"; exit 1; fi
if [[ ($FIRST_INSTALL -eq 1 || "$REPLACE_DATA" == "--replace-data") && ( ! -f "$TMP/.env" || ! -d "$TMP/data" ) ]]; then
  echo "В архиве нет .env или data/. Соберите полный архив (pack_for_server.ps1 без -CodeOnly)."; exit 1
fi
if [[ $FIRST_INSTALL -eq 1 || "$REPLACE_DATA" == "--replace-data" ]]; then
  echo "   Копирую .env и data/ из архива"
  [[ -d "$APP_DIR/data" ]] && cp -a "$APP_DIR/data" "$APP_DIR/data.backup.$(date +%Y%m%d-%H%M%S)"
  rm -rf "$APP_DIR/data"
else
  echo "   .env и data/ на сервере сохраняю (обновляется только код)"
  rm -rf "$TMP/data" "$TMP/.env"
fi
# Код заменяется целиком; .env и data/ сервера не трогаются, если их нет в TMP.
find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data ! -name '.env' ! -name '.venv' ! -name 'data.backup.*' -exec rm -rf {} +
cp -a "$TMP"/. "$APP_DIR"/
rm -rf "$TMP"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"

echo "== 4/6 Python $PY_VERSION и зависимости (через uv)"
sudo -u "$APP_USER" -H bash -lc '
  set -euo pipefail
  if ! command -v uv >/dev/null 2>&1 && [[ ! -x "$HOME/.local/bin/uv" ]]; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi
  export PATH="$HOME/.local/bin:$PATH"
  cd '"$APP_DIR"'
  uv python install '"$PY_VERSION"'
  [[ -x .venv/bin/python ]] || uv venv --python '"$PY_VERSION"' .venv
  uv pip install --python .venv/bin/python -r requirements.txt
'

echo "== 5/6 Служба systemd (автозапуск и перезапуск при сбое)"
cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=Altegio report bot
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python -u bot.py
Restart=always
RestartSec=10
Environment=PYTHONUTF8=1

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null

echo "== 6/6 Запуск"
systemctl restart "$SERVICE"
sleep 8
if systemctl is-active --quiet "$SERVICE"; then
  echo "ГОТОВО: бот работает. Журнал:  sudo journalctl -u $SERVICE -f"
else
  echo "Бот не запустился. Последние строки журнала:"
  journalctl -u "$SERVICE" -n 40 --no-pager
  exit 1
fi
