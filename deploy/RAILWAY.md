# Railway'ga joylash

Bitta GitHub repozitoriy, bitta Dockerfile, uchta xizmat va bitta Postgres. Taxminan 20 daqiqa.

## 1. Loyiha va baza

1. [railway.com](https://railway.com) → **New Project** → **Deploy from GitHub repo** → `Avtomaktab`.
   Railway Dockerfile'ni o'zi topadi. Bu birinchi xizmat **web** bo'ladi.
2. Loyihada **+ Create → Database → PostgreSQL**.

## 2. web xizmati

**Variables** bo'limiga qo'shing:

| O'zgaruvchi | Qiymat |
| --- | --- |
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (Railway ro'yxatidan tanlanadi) |
| `DJANGO_SECRET_KEY` | 50+ belgili tasodifiy matn (Railway'da **Generate** tugmasi bor) |
| `DJANGO_DEBUG` | `0` |
| `SERVICE_ROLE` | `web` |
| `DJANGO_ALLOWED_HOSTS` | o'z domeningiz, masalan `crm.avtomaktab.uz` (faqat Railway domeni bo'lsa shart emas) |

Keyin:
- **Settings → Networking → Generate Domain** (yoki o'z domeningizni ulang).
- **Volumes → New Volume**, mount path: `/app/media` (chek va topshiriqnoma rasmlari shu yerda saqlanadi).

## 3. bot va cron xizmatlari

Ikkalasi ham shu repozitoriydan: **+ Create → GitHub Repo → Avtomaktab** (ikki marta).
Har biriga web'dagi `DATABASE_URL`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` ni qo'shing (yoki **Shared Variables** qiling) va:

| Xizmat | `SERVICE_ROLE` | Qo'shimcha |
| --- | --- | --- |
| bot | `bot` | `TELEGRAM_BOT_TOKEN` = @BotFather bergan token |
| cron | `cron` | yo'q (00:05 tabel va 20:00 hisobot Toshkent vaqti bilan ishlaydi) |

`TELEGRAM_BOT_TOKEN` ni **cron** xizmatiga ham qo'shing: kunlik hisobotni u yuboradi.
web xizmatiga ham qo'shing: tasdiqlash xabarlarini web yuboradi.

Bu ikki xizmatga domen kerak emas.

## 4. Birinchi kirish

Saytni oching: bazada hali hech kim bo'lmasa, **birinchi sozlash** sahifasi chiqadi. Bosh direktor hisobini
shu yerda yaratasiz va to'g'ridan-to'g'ri **Sozlamalar** ga kirasiz:

- **Foydalanuvchilar**: xodim qo'shish, rol va filial berish, parol o'rnatish.
- **Rollar**: tayyor rollarni o'zgartirish yoki yangi rol qo'shish (huquqlarni belgilab).
- Filiallar, toifalar, guruhlar, ustozlar, ish kunlari, bayramlar, xizmatchilar, Excel import.

Har bir xodim kirgach o'z roliga mos oynani ko'radi (direktor: rahbar paneli; kassir: o'quvchilar).

## Zaxira nusxa

Postgres xizmatida **Backups** yoqing (Railway o'zi saqlaydi). Ilova ichidagi zaxira faqat o'z serverda
(`BACKUP_DIR`) ishlaydi.

## Yangilash

GitHub'dagi `main` ga yangi kod tushishi bilan Railway uchala xizmatni o'zi qayta yig'adi.
Baza migratsiyalari web ishga tushganda avtomatik bajariladi.

### Shell'siz admin yaratish

web xizmatining **Variables** bo'limiga `DJANGO_SUPERUSER_USERNAME` va `DJANGO_SUPERUSER_PASSWORD` qo'shing.
Keyingi ishga tushishda shu login bosh direktor sifatida yaratiladi, bor bo'lsa paroli yangilanadi.
Kirgandan keyin parol o'zgaruvchisini o'chiring.
