# Serverga joylash qo'llanmasi

Taxminan 30 daqiqa. Kerak bo'ladi: server, domen (tavsiya), Telegram bot tokeni.

## 1. Server

- Ubuntu 24.04 (yoki 22.04), kamida **2 vCPU, 2 GB RAM, 30 GB SSD**.
- Joylashuv: Toshkent. O'quvchilarning shaxsiy ma'lumotlari (pasport, JSHSHIR) saqlanadi,
  shuning uchun O'zbekistondagi data-markaz eng xavfsiz yo'l.
- Provayderdan olasiz: server IP manzili va root paroli (yoki SSH kaliti).

## 2. Domen (tavsiya etiladi)

- Masalan `avtomaktab.uz` yoki mavjud saytingizning `crm.saytingiz.uz` subdomeni.
- Domen sozlamalarida **A yozuvi** qo'shing: nom `@` (yoki `crm`), qiymat: server IP.
- Domen bo'lsa HTTPS (qulf belgisi) avtomatik ishlaydi. Domensiz faqat sinov uchun.

## 3. Telegram bot

1. Telegram'da @BotFather → `/newbot` → nom va username bering.
2. Bergan tokenni hech kimga yubormang; uni faqat o'rnatish skripti so'raganda serverga kiritasiz.

## 4. O'rnatish

1. Kompyuterda terminal (Windows: PowerShell) oching va serverga ulaning:
   `ssh root@SERVER_IP`
2. GitHub'da `deploy/install.sh` faylini oching → **Raw** → hammasini nusxalang.
3. Serverda: `nano install.sh` → joylang → `Ctrl+O`, `Enter`, `Ctrl+X`.
4. `bash install.sh`
5. Skript bitta kalit (ssh-ed25519 ...) chiqaradi. GitHub'da: repozitoriy → **Settings → Deploy keys →
   Add deploy key** → kalitni joylang (Allow write access belgilamang) → saqlang. Serverga qaytib Enter bosing.
6. Domen va bot tokenini so'raydi. Keyin hammasini o'zi o'rnatadi (5–10 daqiqa).
7. Oxirida direktor login va parolini yaratasiz.

## 5. Birinchi sozlash

1. `https://DOMEN/admin/` → **Filiallar**: "Markaziy ofis" (Markaziy ofis belgisi bilan) va 4 ta filial.
2. **Xodimlar**: markaziy kassir, buxgalter, har filial kassiri. Telefon raqamini to'g'ri yozing:
   bot xodimni shu raqam orqali taniydi.
3. Ustozlar, haftalik ish jadvali va bayramlar.
4. `https://DOMEN/sozlamalar/import/` → Excel orqali guruhlar, o'quvchilar, kassa qoldiqlari, qarzlar.
5. Har bir xodim botga `/start` yozib, telefon raqamini yuboradi.

## Kundalik ishlar (avtomatik)

| Vaqt | Ish |
| --- | --- |
| 00:05 | Ustozlar tabeli yoziladi |
| 03:00 | Baza zaxira nusxasi (oxirgi 14 kun saqlanadi) |
| 20:00 | Direktorga kunlik hisobot Telegram'da |

## Foydali buyruqlar (serverda, `/opt/avtomaktab` papkasida)

| Buyruq | Nima qiladi |
| --- | --- |
| `bash deploy/install.sh` | Yangi versiyani o'rnatish (ma'lumotlar saqlanadi) |
| `docker compose ps` | Hammasi ishlayaptimi |
| `docker compose logs -f web` | Xatolarni ko'rish |
| `docker compose exec cron ls /backups` | Zaxira nusxalar ro'yxati |
| `nano .env` keyin `docker compose up -d` | Bot tokeni yoki domenni o'zgartirish |
