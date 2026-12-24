#!/bin/bash
# Установка/обновление Visumcenter на чистом Ubuntu VPS (Hostinger) за Cloudflare.
# Запуск от root (веб-консоль hPanel):
#   curl -fsSL https://raw.githubusercontent.com/levwein-art/solo-florentin/<ветка>/deploy/vps-install.sh | BRANCH=<ветка> bash
# Повторный запуск = обновление кода и перезапуск; .env и данные не трогаются.
# Секреты генерируются на сервере и никуда не выводятся. Всё в тестовом режиме (все *_LIVE=0).
set -euo pipefail
BRANCH=${BRANCH:-main}
DOMAIN=${DOMAIN:-soloflorentin.de}
APP_DIR=${APP_DIR:-/docker/visum-center}
REPO=${REPO:-https://github.com/levwein-art/solo-florentin.git}

echo "== 1/5 пакеты и Docker"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl openssl ufw ca-certificates >/dev/null
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

echo "== 2/5 код ($BRANCH)"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch -q origin "$BRANCH"
  git -C "$APP_DIR" checkout -q -B "$BRANCH" FETCH_HEAD
else
  mkdir -p "$(dirname "$APP_DIR")"
  git clone -q --branch "$BRANCH" "$REPO" "$APP_DIR"
fi
cd "$APP_DIR"

echo "== 3/5 .env"
if [ ! -f .env ]; then
  umask 077
  FERNET=$(openssl rand -base64 32 | tr '+/' '-_')
  cat > .env <<EOF
APP_ENV=prod
SECRET_KEY=$(openssl rand -hex 32)
FILE_ENCRYPTION_KEY=$FERNET
POSTGRES_PASSWORD=$(openssl rand -hex 24)
DOMAIN=$DOMAIN, www.$DOMAIN, meta.$DOMAIN
PUBLIC_BASE_URL=https://$DOMAIN
ANTHROPIC_API_KEY=
WHISPER_BACKEND=off
DOC_AI_CHECK=0
TELEPHONY_PROVIDER=off
VC_TELEPHONY_LIVE=0
VC_MAIL_LIVE=0
LEGAL_FINAL=0
EOF
  echo "   .env создан (секреты сгенерированы, не показываются)"
else
  echo "   .env уже есть, не трогаю"
fi

echo "== 4/5 firewall: SSH + HTTP/HTTPS"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null

echo "== 5/5 запуск"
docker compose up -d --build
for i in $(seq 1 40); do
  if docker compose exec -T app python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')" 2>/dev/null; then
    echo "OK: приложение отвечает. Сайт: https://$DOMAIN (после переноса DNS на Cloudflare)"
    docker compose ps
    exit 0
  fi
  sleep 3
done
echo "ОШИБКА: приложение не ответило за 2 минуты"; docker compose ps; docker compose logs --tail 60 app; exit 1
