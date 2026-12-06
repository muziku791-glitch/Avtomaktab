#!/bin/sh
# Bitta Docker image, uchta xizmat. Qaysi biri ishlashini SERVICE_ROLE belgilaydi:
#   web (standart) · bot · cron
set -e
case "${SERVICE_ROLE:-web}" in
  web)
    python manage.py migrate --noinput
    python manage.py ensure_admin
    exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers "${WEB_WORKERS:-3}" --timeout 60
    ;;
  bot)
    exec python -m bot.main
    ;;
  cron)
    exec python deploy/scheduler.py
    ;;
  *)
    echo "Noma'lum SERVICE_ROLE: $SERVICE_ROLE (web, bot yoki cron bo'lishi kerak)"; exit 1
    ;;
esac
