#!/usr/bin/env bash
# Avtomaktab tizimini toza Ubuntu 22.04/24.04 serverga o'rnatish.
# Ishga tushirish (root sifatida):  bash install.sh
# Qayta ishga tushirsangiz, mavjud .env va ma'lumotlar saqlanib qoladi (faqat yangilanadi).
set -euo pipefail

REPO_SSH="git@github.com:muziku791-glitch/Avtomaktab.git"
APP_DIR="/opt/avtomaktab"

if [ "$(id -u)" -ne 0 ]; then echo "Root sifatida ishga tushiring: sudo bash install.sh"; exit 1; fi

echo "== 1/5 Docker o'rnatilmoqda =="
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -y
  apt-get install -y ca-certificates curl git
  curl -fsSL https://get.docker.com | sh
fi
command -v git >/dev/null 2>&1 || apt-get install -y git

echo "== 2/5 GitHub'dan kodni olish =="
if [ ! -d "$APP_DIR/.git" ]; then
  KEY=/root/.ssh/avtomaktab_deploy
  if [ ! -f "$KEY" ]; then
    mkdir -p /root/.ssh && chmod 700 /root/.ssh
    ssh-keygen -t ed25519 -N "" -C "avtomaktab-server" -f "$KEY" >/dev/null
  fi
  printf 'Host github.com\n  IdentityFile %s\n  StrictHostKeyChecking accept-new\n' "$KEY" >> /root/.ssh/config
  echo
  echo "Quyidagi kalitni GitHub'ga qo'shing:"
  echo "  Repozitoriy -> Settings -> Deploy keys -> Add deploy key (Allow write access BELGILAMANG)"
  echo
  cat "$KEY.pub"
  echo
  read -r -p "Qo'shib bo'lgach Enter bosing..." _
  git clone "$REPO_SSH" "$APP_DIR"
else
  git -C "$APP_DIR" pull --ff-only
fi
cd "$APP_DIR"

echo "== 3/5 Sozlamalar (.env) =="
if [ ! -f .env ]; then
  read -r -p "Domen (masalan avtomaktab.uz). Domen bo'lmasa bo'sh qoldiring: " DOMAIN
  read -r -s -p "Telegram bot tokeni (@BotFather). Hozircha bo'lmasa bo'sh qoldiring: " TOKEN; echo
  SECRET=$(openssl rand -hex 32)
  DBPASS=$(openssl rand -hex 16)
  IP=$(curl -fsS https://api.ipify.org || hostname -I | awk '{print $1}')
  if [ -n "$DOMAIN" ]; then SITE="$DOMAIN"; HOSTS="$DOMAIN"; else SITE=":80"; HOSTS="$IP"; fi
  cat > .env <<ENV
SITE_DOMAIN=$SITE
DJANGO_SECRET_KEY=$SECRET
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=$HOSTS
POSTGRES_DB=avtomaktab
POSTGRES_USER=avtomaktab
POSTGRES_PASSWORD=$DBPASS
POSTGRES_HOST=db
TELEGRAM_BOT_TOKEN=$TOKEN
UNDELIVERED_CASH_ALERT_DAYS=7
ENV
  chmod 600 .env
  if [ -z "$DOMAIN" ]; then
    echo "DIQQAT: domensiz ishlaganda HTTPS yo'q va kirish cookie'lari ishlamaydi."
    echo "Sinov uchun .env da DJANGO_DEBUG=1 qilib turing, domen ulangach 0 ga qaytaring."
    sed -i 's/^DJANGO_DEBUG=0/DJANGO_DEBUG=1/' .env
  fi
fi

echo "== 4/5 Ishga tushirish =="
docker compose up -d --build

echo "== 5/5 Tekshiruv =="
sleep 10
docker compose ps
if ! docker compose exec -T web python manage.py shell -c "from apps.accounts.models import User; import sys; sys.exit(0 if User.objects.filter(is_superuser=True).exists() else 1)"; then
  echo
  echo "Birinchi administrator (direktor) hisobini yarating:"
  docker compose exec web python manage.py createsuperuser
  docker compose exec -T web python manage.py shell -c "from apps.accounts.models import User, Role; User.objects.filter(is_superuser=True).update(role=Role.DIRECTOR)"
fi

echo
echo "Tayyor. Manzil: https://$(grep ^DJANGO_ALLOWED_HOSTS .env | cut -d= -f2)/"
echo "Keyingi qadam: /admin/ da filiallarni (markaziy ofisni 'Markaziy ofis' belgisi bilan) va xodimlarni qo'shing."
echo "Yangilash uchun shu skriptni qayta ishga tushiring."
