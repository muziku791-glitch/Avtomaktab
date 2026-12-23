# Avtomaktab boshqaruv tizimi

Ko'p filialli avtomaktab uchun web dastur va Telegram bot: o'quvchilar va guruhlar, shartnoma va qisman to'lovlar,
filial kassalari (savdo va xarajat), markaziy kassaga topshirish va inkassatsiya, bosh buxgalter tasdig'i bilan xarajatlar,
yangi o'quvchilar hujjat tekshiruvi, MyGov PDF solishtirish, kassa daftari (Excel/PDF), tashqi haq-qarz va franshizasiz avtomaktablar,
ustozlar tabeli va maoshi.

Reja hujjati: https://claude.ai/artifact/59PMVEiaKrPvvfzNAPjh4W

## Pul qoidalari (apps/finance/services.py)

- Har bir pul harakati `LedgerEntry` (pul jurnali) orqali yoziladi; kassa qoldig'i faqat jurnaldan hisoblanadi.
- Naqd to'lov filialning **kirim kassasiga** tushadi. Karta, terminal va bank o'tkazmasi **markaziy bank hisobiga**
  yoziladi, markaziy kassir tasdiqlagach o'quvchi qarzi kamayadi.
- Filialda ikki kassa: **savdo (kirim)** va **xarajat**. Savdo kassasidan xarajat qilib bo'lmaydi: pul markaziy kassaga
  yoki inkassatsiya bilan tanlangan bank hisobiga yuboriladi (bank hisoblari: Sozlamalar → Bank hisoblari).
- Xarajat kassasiga markaz oylik pul yuboradi; ortgan pulni filial markazga qaytarishi mumkin.
- Har bir o'tkazma qabul qiluvchi "Qabul qildim" bosmaguncha "yo'lda" holatida turadi. Savdo puli shu paytgacha
  filial qoldig'ida ko'rinadi, lekin band: qayta yuborib bo'lmaydi va kassadan faqat qabul qilinganda yechiladi. Naqdni markaziy kassir yoki
  bosh buxgalter, inkassatsiyani faqat bosh buxgalter qabul qiladi.
- Har bir xarajat, pul so'rovi va pul qaytarish **bosh buxgalter** tasdig'idan o'tadi (summa chegarasi yo'q).
  Yozilgan xarajat puli kassadan faqat tasdiqdan keyin yechiladi; tasdiq kutayotgan summa "band" hisoblanadi.
- Yangi o'quvchi hujjatlari (pasport, JSHSHIR, tug'ilgan sana, shartnoma, to'lov) bosh buxgalter tekshiruvidan o'tadi:
  tasdiqlash, kutishga qo'yish yoki rad etish (izoh bilan); menejer tuzatib qayta yuboradi.
- MyGov PDF'i JSHSHIR bo'yicha solishtiriladi (`apps/students/mygov.py`): mos kelganlarning ismi MyGov bo'yicha
  to'g'rilanadi, bizda topilmaganlar qizil ro'yxatda turadi.
- Markaziy kassadan bankka topshirishni kassir yozadi, buxgalter tasdiqlaydi; bankdan naqd olishni buxgalter yozadi,
  kassir tasdiqlaydi. Bank hisobidan xarajatni (soliq, ijara, kommunal) bosh buxgalter yozadi.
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
python manage.py demo_data      # test ma'lumotlari (4 filial, ~220 o'quvchi, kassa harakatlari); parol demo12345
python manage.py demo_data --clear   # test ma'lumotlarini to'liq o'chirish
python manage.py runserver      # http://localhost:8000/  (sozlamalar: /admin/)
python manage.py test           # pul qoidalari testlari
```

Tabel har kuni yozilishi uchun cron: `python manage.py fill_timesheet`.

Railway: [deploy/RAILWAY.md](deploy/RAILWAY.md). O'z server: [deploy/QOLLANMA.md](deploy/QOLLANMA.md) (bitta skript: `deploy/install.sh`; Postgres, web, bot, Caddy HTTPS, kunlik vazifalar va zaxira nusxa).

## Web oynalar (B dizayn)

| Manzil | Oyna |
| --- | --- |
| `/` | Direktor paneli (faqat ko'rish): bugungi tushum va xarajat, qoldiqlar, oylik foyda, filiallar solishtiruvi, qarzlar |
| `/oquvchilar/` | O'quvchilar ro'yxati, qidiruv, qarzdorlar |
| `/oquvchilar/yangi/` | O'quvchi qabul qilish va birinchi to'lov |
| `/shartnoma/<id>/` | To'lov qabul qilish, boshqa guruhga o'tkazish, pul qaytarish so'rovi |
| `/kassalar/` | Kassalar, markazga topshirish, "Qabul qildim", bank to'lovlarini tasdiqlash |
| `/xarajatlar/` | Xarajat yozish, buxgalter tasdig'i, qo'shimcha pul so'rovi |
| `/buxgalter/` | Bosh buxgalter oynasi: tasdiqlar, yangi o'quvchilar tekshiruvi |
| `/tolov-olish/` | O'quvchini topib to'lov olish (telefonda pastki menyuning o'rtadagi tugmasi) |
| `/oquvchilar/eski/` | Dasturgacha o'qiyotgan o'quvchini qo'lda kiritish: oldingi to'lovi kassaga tushmaydi |
| `/sozlamalar/boshlangich-qoldiq/` | Kassa va bankning boshlang'ich qoldig'i |
| `/markaz/` | Markaziy kassir oynasi: kelgan pulni qabul qilish, filialga va o'quvchiga pul berish, bankka topshirish |
| `/filial/` | Filial menejeri oynasi: ikki kassa qoldig'i, yo'ldagi pul, qaytarilgan o'quvchilar |
| `/kassa-daftari/` | Kassa daftari: sana va xarajat turi filtri, Excel, PDF, chop etish |
| `/mygov/` | MyGov PDF yuklash, MyGov'ga yuklanganlar, bizda topilmaganlar |
| `/haq-qarz/` | Tashqi haq-qarz: xizmatchilar turlari bo'yicha, tashqi avtomaktablar, guruhlar qarzi |
| `/sozlamalar/import/` | Excel shablonlari va boshlang'ich ma'lumotni yuklash (direktor, buxgalter) |

## Excel import

Tartib: guruhlar → o'quvchilar (shu kungacha to'langan summa bilan) → kassa qoldiqlari → xizmatchilarga qarz.
Faylda bitta xato bo'lsa ham hech narsa yozilmaydi; xatolar qator raqami bilan ko'rsatiladi.
Eski to'lovlar pul jurnaliga emas, shartnomaga "oldingi to'lov" sifatida yoziladi (qarzni to'g'ri ko'rsatish uchun).

## Telegram

Botni ishga tushirish: `python -m bot.main`. Xodim botga telefon raqamini yuboradi va tizimdagi rolga ulanadi.

| Hodisa | Kimga | Tugma |
| --- | --- | --- |
| Filial pulni markazga yubordi | Markaziy kassir | Qabul qildim |
| Karta/terminal/o'tkazma to'lovi | Markaziy kassir | Tasdiqlash / Rad etish |
| Xarajat so'rovi | Direktor | Tasdiqlash / Rad etish |
| Xarajat tasdiqlandi | Markaziy kassir, so'ragan xodim | — |
| Markaz xarajat pulini yubordi | Filial kassiri | Qabul qildim |
| O'tkazma qabul qilindi / kamomad bilan | Direktor, yuborgan xodim | — |
| Pul qaytarish so'rovi | Direktor | Tasdiqlash / Rad etish |

Cron (Toshkent vaqti):

```
5 0 * * *  python manage.py fill_timesheet   # tabel
0 20 * * * python manage.py daily_report     # direktorga kunlik hisobot + topshirilmagan pul ogohlantirishi
```

## Keyingi qadamlar

1. Tashqi xizmatchilar va ustozlar tabeli uchun alohida web oynalar.
2. Mobil telefonda qulayroq kassir oynasi.
