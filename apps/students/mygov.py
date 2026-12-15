"""MyGov PDF ro'yxatini o'qish va bizdagi o'quvchilar bilan JSHSHIR bo'yicha solishtirish.

Asosiy shakl — YHXX "Ro'yxatdan o'tkazilganlik xaqida xabarnoma" (my.gov.uz):
  sarlavhada "112-sonli “B” toifaga ... o'quv guruhini", "O'qish tugash sanasi: 02-03-2027";
  jadvalda F.I.SH | JSHSHIR | Pasport | Tug'ilgan sana; keyingi betlarda jadval sarlavhasiz davom etadi.
Boshqa shakllar uchun:
1) jadval sarlavhasidan ustunlar topiladi (JSHSHIR, F.I.Sh, toifa, sinf/guruh, instruktor, tugash sanasi...);
2) sarlavha topilmasa, har bir qatordan 14 xonali raqam (JSHSHIR) va uning atrofidagi ma'lumot olinadi.
"""

import re
from datetime import date

from django.db import transaction
from django.utils import timezone

from .models import Enrollment, ExternalStudent, MyGovRecord, MyGovUpload

PINFL_RE = re.compile(r"(?<!\d)(\d{14})(?!\d)")
DATE_RE = re.compile(r"(\d{2})[./-](\d{2})[./-](\d{4})|(\d{4})-(\d{2})-(\d{2})")
CATEGORY_RE = re.compile(r"^(A1?|B1?|BE|C1?E?|CE|D1?E?|DE|BC|BC1|Tm|Tb|M)$", re.IGNORECASE)

HEADERS = {
    "pinfl": ("jshshir", "pinfl", "жшшир", "пинфл", "shaxsiy raqam"),
    "full_name": ("f.i.sh", "f.i.o", "fish", "fio", "ф.и.ш", "ф.и.о", "фио", "familiya", "фамилия"),
    "category": ("toifa", "тоифа", "toyifa", "категор", "kategor"),
    "class_number": ("sinf", "guruh", "группа", "гуруҳ", "синф"),
    "instructor": ("instruktor", "инструктор", "o'qituvchi", "ustoz"),
    "end_date": ("tugash", "yakun", "окончан", "тугаш", "якун"),
    "passport": ("pasport", "паспорт"),
    "birth_date": ("tug‘ilgan", "tug'ilgan", "tugilgan", "tugʻilgan", "туғилган", "рождения"),
}
# Hujjat sarlavhasi: guruh (sinf) raqami, toifa va o'qish tugash sanasi butun ro'yxatga tegishli.
DOC_GROUP_RE = re.compile(r"(\d+)\s*-?\s*sonli\s*[“\"'«]?\s*([A-Za-z]{1,3}\d?)\s*[”\"'»]?\s*toifa", re.IGNORECASE)
DOC_END_RE = re.compile(r"tugash\s+sanasi\s*:?\s*(\d{2}[./-]\d{2}[./-]\d{4})", re.IGNORECASE)
DOC_START_RE = re.compile(r"boshlanish\s+sanasi\s*:?\s*(\d{2}[./-]\d{2}[./-]\d{4})", re.IGNORECASE)


def _clean(cell) -> str:
    return re.sub(r"\s+", " ", str(cell or "")).strip()


def _date(text: str):
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        if m.group(1):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
    except ValueError:
        return None


def _header_map(row):
    found = {}
    for i, cell in enumerate(row):
        low = _clean(cell).lower()
        for key, words in HEADERS.items():
            if key not in found and any(w in low for w in words):
                found[key] = i
    return found if "pinfl" in found else None


def _is_name(text: str) -> bool:
    letters = re.sub(r"[^A-Za-zА-Яа-яЎўҚқҒғҲҳЁё'ʻʼ‘ ]", "", text)
    return len(text.split()) >= 2 and len(letters) >= len(text) * 0.8


def _guess_row(cells):
    """Sarlavhasiz qator: 14 xonali raqamni topib, qolganini taxmin qiladi."""
    pinfl = next((PINFL_RE.search(c).group(1) for c in cells if PINFL_RE.search(c)), None)
    if not pinfl:
        return None
    # Birinchi ustundagi tartib raqami (1, 2, 3...) sinf raqami deb olinmasin.
    body = cells[1:] if cells and re.fullmatch(r"\d{1,4}[.)]?", cells[0]) else cells
    rest = [c for c in body if c and pinfl not in c]
    names = [c for c in rest if _is_name(c)]
    dates = [d for d in (_date(c) for c in rest) if d]
    cats = [c for c in rest if CATEGORY_RE.match(c)]
    classes = [c for c in rest if re.fullmatch(r"\d{1,6}(-?[A-Za-z])?", c)]
    return {
        "pinfl": pinfl,
        "full_name": names[0] if names else "",
        "instructor": names[1] if len(names) > 1 else "",
        "category": cats[0].upper() if cats else "",
        "class_number": classes[-1] if classes else "",
        "end_date": max(dates) if dates else None,
    }


def _rows_from_tables(tables, cols=None):
    """cols — oldingi betda topilgan ustunlar: jadval keyingi betda sarlavhasiz davom etadi."""
    out = []
    for table in tables:
        for raw in table:
            cells = [_clean(c) for c in raw]
            if not any(cells):
                continue
            header = _header_map(cells)
            if header:
                cols = header
                continue
            if cols:
                get = lambda k: cells[cols[k]] if k in cols and cols[k] < len(cells) else ""  # noqa: E731
                m = PINFL_RE.search(get("pinfl"))
                if not m:
                    continue
                out.append({
                    "pinfl": m.group(1), "full_name": get("full_name"), "category": get("category").upper()[:8],
                    "class_number": get("class_number")[:40], "instructor": get("instructor")[:160],
                    "end_date": _date(get("end_date")), "passport": get("passport").replace(" ", "")[:20],
                    "birth_date": _date(get("birth_date")),
                })
            else:
                row = _guess_row(cells)
                if row:
                    out.append(row)
    return out, cols


def doc_info(text: str) -> dict:
    """Hujjat sarlavhasidan guruh raqami, toifa, boshlanish va tugash sanasi."""
    text = re.sub(r"\s+", " ", text or "")
    info = {}
    m = DOC_GROUP_RE.search(text)
    if m:
        info["class_number"], info["category"] = m.group(1), m.group(2).upper()
    m = DOC_END_RE.search(text)
    if m:
        info["end_date"] = _date(m.group(1))
    m = DOC_START_RE.search(text)
    if m:
        info["start_date"] = _date(m.group(1))
    return info


def _rows_from_text(text):
    out = []
    for line in text.splitlines():
        m = PINFL_RE.search(line)
        if not m:
            continue
        before, after = line[:m.start()], line[m.end():]
        name = re.sub(r"^\s*\d+[.)]?\s*", "", before).strip(" ,;|")
        if not _is_name(name):
            parts = re.split(r"\s{2,}|\t|\|", after.strip())
            name = next((p for p in parts if _is_name(p)), "")
        tokens = after.split()
        cats = [t for t in tokens if CATEGORY_RE.match(t)]
        dates = [d for d in (_date(t) for t in tokens) if d]
        out.append({"pinfl": m.group(1), "full_name": name, "category": cats[0].upper() if cats else "",
                    "class_number": "", "instructor": "", "end_date": max(dates) if dates else None})
    return out


def parse_pdf(fileobj):
    import pdfplumber

    rows, cols, info = [], None, {}
    with pdfplumber.open(fileobj) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if not info:
                info = doc_info(text)
            page_rows, cols = _rows_from_tables(page.extract_tables(), cols)
            if not page_rows:
                page_rows = _rows_from_text(text)
            rows.extend(page_rows)
    unique = {}
    for r in rows:
        r.setdefault("passport", "")
        r.setdefault("birth_date", None)
        # Sarlavhadagi guruh, toifa va tugash sanasi qatorda bo'lmasa, hamma qatorga yoziladi.
        for key in ("class_number", "category", "end_date"):
            if info.get(key) and not r.get(key):
                r[key] = info[key]
        unique.setdefault(r["pinfl"], r)  # bir odam ikki marta chiqsa, birinchisi olinadi
    return list(unique.values())


def nice_case(text: str) -> str:
    """'ALIYEV VALI O'G'LI' -> 'Aliyev Vali O'g'li'. Aralash yozilgan bo'lsa, o'zgartirilmaydi."""
    text = _clean(text)
    if text and text != text.upper():
        return text
    return " ".join(w[:1].upper() + w[1:].lower() for w in text.split(" "))


def split_name(full: str):
    parts = nice_case(full).split(" ")
    if len(parts) == 1:
        return parts[0], "", ""
    return parts[0], parts[1], " ".join(parts[2:])


def find_enrollment(pinfl: str):
    return (Enrollment.objects.filter(student__pinfl=pinfl)
            .exclude(status__in=[Enrollment.Status.CANCELLED, Enrollment.Status.TRANSFERRED])
            .select_related("student", "group").order_by("-date").first())


@transaction.atomic
def create_preview(*, fileobj, user) -> MyGovUpload:
    """PDF'ni o'qiydi va hali hech narsani o'zgartirmasdan solishtirish natijasini saqlaydi."""
    upload = MyGovUpload.objects.create(file=fileobj, uploaded_by=user)
    upload.file.open("rb")
    try:
        rows = parse_pdf(upload.file)
    finally:
        upload.file.close()
    for r in rows:
        rec = MyGovRecord(upload=upload, pinfl=r["pinfl"], full_name=r["full_name"][:255] or "—",
                          category=r["category"][:8], class_number=r["class_number"], instructor=r["instructor"],
                          end_date=r["end_date"], passport=r["passport"], birth_date=r["birth_date"])
        enr = find_enrollment(r["pinfl"])
        ext = None if enr else ExternalStudent.objects.filter(pinfl=r["pinfl"]).order_by("-date").first()
        if enr:
            rec.enrollment, rec.status, rec.old_name = enr, MyGovRecord.Status.MATCHED, _full(enr.student)
        elif ext:
            rec.external_student, rec.status, rec.old_name = ext, MyGovRecord.Status.MATCHED, _full(ext)
        rec.save()
    return upload


def _full(person) -> str:
    return " ".join(x for x in (person.last_name, person.first_name, person.middle_name) if x)


@transaction.atomic
def apply_upload(*, upload: MyGovUpload, user) -> int:
    """Mos kelganlarning ismini MyGov bo'yicha to'g'rilaydi va 'MyGov'ga yuklanganlar'ga o'tkazadi."""
    if not user.can("accounting"):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Bu amal uchun huquqingiz yo'q.")
    upload = MyGovUpload.objects.select_for_update().get(pk=upload.pk)
    if upload.applied:
        return 0
    now = timezone.now()
    count = 0
    for rec in upload.records.filter(status=MyGovRecord.Status.MATCHED).select_related("enrollment__student", "external_student"):
        person = rec.enrollment.student if rec.enrollment_id else rec.external_student
        fields = []
        if rec.full_name and rec.full_name != "—":
            person.last_name, person.first_name, person.middle_name = split_name(rec.full_name)
            fields += ["last_name", "first_name", "middle_name"]
        # Bizda bo'sh bo'lsa, pasport va tug'ilgan sana MyGov'dan to'ldiriladi.
        if rec.passport and not person.passport:
            person.passport = rec.passport
            fields.append("passport")
        if rec.birth_date and not person.birth_date:
            person.birth_date = rec.birth_date
            fields.append("birth_date")
        if fields:
            person.save(update_fields=fields)
        target = rec.enrollment or rec.external_student
        target.mygov_at = now
        target.mygov_class_number = rec.class_number
        target.mygov_instructor = rec.instructor
        target.mygov_end_date = rec.end_date
        fields = ["mygov_at", "mygov_class_number", "mygov_instructor", "mygov_end_date"]
        if rec.enrollment_id:
            target.mygov_category = rec.category
            fields.append("mygov_category")
        target.save(update_fields=fields)
        count += 1
    upload.applied = True
    upload.save(update_fields=["applied"])
    return count


def dismiss_record(*, record: MyGovRecord, user, reason: str):
    if not user.can("accounting"):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Bu amal uchun huquqingiz yo'q.")
    from django.core.exceptions import ValidationError
    if not reason.strip():
        raise ValidationError("Nima uchun ro'yxatdan olib tashlayotganingizni yozing.")
    record.status = MyGovRecord.Status.DISMISSED
    record.dismissed_by = user
    record.dismiss_reason = reason.strip()
    record.save(update_fields=["status", "dismissed_by", "dismiss_reason"])

