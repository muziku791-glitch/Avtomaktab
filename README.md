# Avtomaktab boshqaruv tizimi

Ko'p filialli avtomaktab uchun web dastur va Telegram bot: o'quvchilar va guruhlar, shartnoma va qisman to'lovlar,
filial kassalari, markaziy kassaga topshirish, direktor tasdig'i bilan xarajat puli, tashqi xizmatchilarga qarz,
ustozlar tabeli va maoshi.

Reja hujjati: https://claude.ai/artifact/59PMVEiaKrPvvfzNAPjh4W

## Pul qoidalari (apps/finance/services.py)

- Har bir pul harakati `LedgerEntry` (pul jurnali) orqali yoziladi; kassa qoldig'i faqat jurnaldan hisoblanadi.
- Naqd to'lov filialning **kirim kassasiga** tushadi. Karta, terminal va bank o'tkazmasi **markaziy bank hisobiga**
  yoziladi, markaziy kassir tasdiqlagach o'quvchi qarzi kamayadi.
- Filial kirim kassasidan xarajat qilib bo'lmaydi: pul faqat markazga topshiriladi.
- Har bir o'tkazma qabul qiluvchi "Qabul qildim" bosmaguncha "yo'lda" holatida turadi.
- Har bir xarajat so'rovi va pul qaytarish bosh direktor tasdig'idan o'tadi (summa chegarasi yo'q).
- Guruhga o'tkazishda to'langan summa yangi shartnomaga o'tadi, kassalarda pul harakatlanmaydi.

## Tuzilma

| Papka | Nima bor |
| --- | --- |
| `apps/accounts` | Filiallar, xodimlar, rollar |
| `apps/students` | Toifalar, guruhlar, o'quvchilar, shartnomalar, guruhga o'tkazish |
| `apps/finance` | Kassalar, pul jurnali, to'lovlar, o'tkazmalar, xarajatlar, qaytarishlar, xizmatchilar, hisobotlar |
| `apps/staff` | Ustozlar, ish kalendari, avtomatik tabel, maosh |
| `apps/imports` | Excel shablonlari va importlar |
| `bot/` | Telegram bot (aiogram 3) |

## Lokal ishga tushirish

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # DJANGO_DEBUG=1 qiling; POSTGRES_DB bo'sh bo'lsa SQLite ishlatiladi
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver      # http://localhost:8000/admin/
python manage.py test           # pul qoidalari testlari
```

Tabel har kuni yozilishi uchun cron: `python manage.py fill_timesheet`.

Server: `docker compose up -d` (Postgres + web + bot). Shaxsiy ma'lumotlar O'zbekistondagi serverda saqlanishi kerak.

## Keyingi qadamlar

1. Tanlangan dizayn bo'yicha web oynalar (direktor paneli, kassir oynasi, kassalar, tasdiqlar).
2. Excel importni ishlovchi qism (shablonlar tayyor: `apps/imports/templates_xlsx.py`).
3. Botdan xabarnomalar yuborish (yangi o'tkazma, xarajat so'rovi, kunlik hisobot).
