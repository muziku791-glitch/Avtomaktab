"""Oddiy rejalashtiruvchi (alohida cron o'rnatmasdan): har 20 soniyada vaqtni tekshiradi.

00:05 tabel · 20:00 direktorga kunlik hisobot
03:00 PostgreSQL zaxira nusxasi, faqat BACKUP_DIR berilgan bo'lsa (oxirgi 14 tasi saqlanadi).
Railway'da Postgres zaxirasini Railway'ning o'zi qiladi, shuning uchun u yerda BACKUP_DIR kerak emas.
"""

import datetime as dt
import glob
import os
import subprocess
import time
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")
JOBS = {
    (0, 5): ["python", "manage.py", "fill_timesheet"],
    (20, 0): ["python", "manage.py", "daily_report"],
}
KEEP = 14


def backup():
    folder = os.environ.get("BACKUP_DIR")
    if not folder:
        return
    os.makedirs(folder, exist_ok=True)
    name = f"{folder}/avtomaktab-{dt.datetime.now(TZ):%Y%m%d-%H%M}.sql.gz"
    env = dict(os.environ, PGPASSWORD=os.environ.get("POSTGRES_PASSWORD", ""))
    if os.environ.get("DATABASE_URL"):
        args = ["pg_dump", os.environ["DATABASE_URL"]]
    else:
        args = ["pg_dump", "-h", os.environ.get("POSTGRES_HOST", "db"), "-U", os.environ["POSTGRES_USER"], os.environ["POSTGRES_DB"]]
    with open(name, "wb") as out:
        dump = subprocess.Popen(args, stdout=subprocess.PIPE, env=env)
        subprocess.run(["gzip", "-c"], stdin=dump.stdout, stdout=out, check=False)
        dump.wait()
    files = sorted(glob.glob(f"{folder}/avtomaktab-*.sql.gz"))
    for old in files[:-KEEP]:
        os.remove(old)


def main():
    last = None
    while True:
        now = dt.datetime.now(TZ)
        key = (now.hour, now.minute)
        if key != last:
            last = key
            if key in JOBS:
                subprocess.run(JOBS[key], check=False)
            if key == (3, 0):
                backup()
        time.sleep(20)


if __name__ == "__main__":
    main()
