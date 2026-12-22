import io
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Branch, Role, User

from . import mygov
from .models import Category, Enrollment, ExternalSchool, ExternalStudent, Group, MyGovRecord, Student


def make_pdf(rows, header=True):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    data = ([["No", "F.I.Sh", "JSHSHIR", "Toifa", "Sinf raqami", "Instruktor", "Tugash sanasi"]] if header else []) + rows
    buf = io.BytesIO()
    t = Table(data)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))]))
    SimpleDocTemplate(buf, pagesize=landscape(A4)).build([t])
    return buf.getvalue()


def make_notice_pdf(rows):
    """my.gov.uz "Ro'yxatdan o'tkazilganlik xaqida xabarnoma" ko'rinishi: sarlavha matni, jadval, 2-betda sarlavhasiz davomi."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

    st = getSampleStyleSheet()["Normal"]
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))])
    head = [["F.I.SH", "O'quvchining JSHSHIR", "Pasport seriyasi va raqami", "Tug'ilgan sana"]]
    t1, t2 = Table(head + rows[:2]), Table(rows[2:])
    t1.setStyle(grid)
    t2.setStyle(grid)
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build([
        Paragraph("Ro'yxatdan o'tkazilganlik xaqida xabarnoma", st),
        Paragraph("112-sonli \"B\" toifaga qayta tayyorlash o'quv guruhini muvaffaqiyatli ro'yxatdan o'tqazganingizni ma'lum qilamiz.", st),
        Paragraph("O'qish boshlanish sanasi: 10-12-2026 O'qish tugash sanasi: 02-03-2027", st),
        t1, PageBreak(), t2])
    return buf.getvalue()


class MyGovTests(TestCase):
    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        b1 = Branch.objects.create(name="Filial 1")
        self.buh = User.objects.create_user("buh", password="x", role=Role.default("accountant"), branch=self.central)
        self.k1 = User.objects.create_user("k1", password="x", role=Role.default("branch_cashier"), branch=b1)
        g = Group.objects.create(number="101", branch=b1, category=Category.objects.create(code="B"), start_date=date(2026, 12, 1), price=4_000_000)
        st = Student.objects.create(last_name="Aliev", first_name="Vali", pinfl="31234567890123")
        self.enr = Enrollment.objects.create(student=st, group=g, price=4_000_000, date=date(2026, 12, 1), created_by=self.k1,
                                             review_status=Enrollment.Review.APPROVED)
        school = ExternalSchool.objects.create(name="Hamkor")
        self.ext = ExternalStudent.objects.create(school=school, last_name="Karimov", first_name="Ali", pinfl="41234567890123",
                                                  price=1_500_000, date=date(2026, 12, 1), created_by=self.buh)

    ROWS = [
        ["1", "ALIYEV VALI ANVAR O'G'LI", "31234567890123", "B", "101", "Rustamov Jamshid", "15.03.2027"],
        ["2", "KARIMOV ALI", "41234567890123", "B", "102", "Rustamov Jamshid", "20.03.2027"],
        ["3", "NOMA'LUM ODAM", "59999999999999", "B", "103", "Rustamov Jamshid", "20.03.2027"],
    ]

    def test_parse_with_header(self):
        rows = mygov.parse_pdf(io.BytesIO(make_pdf(self.ROWS)))
        self.assertEqual([r["pinfl"] for r in rows], ["31234567890123", "41234567890123", "59999999999999"])
        self.assertEqual(rows[0]["full_name"], "ALIYEV VALI ANVAR O'G'LI")
        self.assertEqual(rows[0]["class_number"], "101")
        self.assertEqual(rows[0]["end_date"], date(2027, 3, 15))

    def test_parse_mygov_notice(self):
        rows = mygov.parse_pdf(io.BytesIO(make_notice_pdf([
            ["ALIYEV VALI\nANVAR O'G'LI", "31234567890123", "AC1234567", "06-09-1997"],
            ["KARIMOV ALI", "41234567890123", "AD7654321", "13-12-2005"],
            ["NOMA'LUM ODAM", "59999999999999", "AE1111111", "14-11-2008"],
        ])))
        self.assertEqual([r["pinfl"] for r in rows], ["31234567890123", "41234567890123", "59999999999999"])
        first = rows[0]
        self.assertEqual(first["full_name"], "ALIYEV VALI ANVAR O'G'LI")
        self.assertEqual((first["class_number"], first["category"], first["end_date"]), ("112", "B", date(2027, 3, 2)))
        self.assertEqual((first["passport"], first["birth_date"]), ("AC1234567", date(1997, 9, 6)))
        # 2-betdagi sarlavhasiz davomida ham tug'ilgan sana tugash sanasi deb olinmaydi
        self.assertEqual((rows[2]["birth_date"], rows[2]["end_date"], rows[2]["class_number"]), (date(2008, 11, 14), date(2027, 3, 2), "112"))

    def test_parse_without_header(self):
        rows = mygov.parse_pdf(io.BytesIO(make_pdf(self.ROWS, header=False)))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["full_name"], "ALIYEV VALI ANVAR O'G'LI")
        self.assertEqual(rows[0]["category"], "B")
        self.assertEqual(rows[0]["class_number"], "101")

    def test_upload_preview_apply_and_dismiss(self):
        self.client.force_login(self.buh)
        r = self.client.post(reverse("mygov"), {"file": SimpleUploadedFile("royxat.pdf", make_pdf(self.ROWS), content_type="application/pdf")})
        rec = MyGovRecord.objects.get(pinfl="59999999999999")
        self.assertRedirects(r, reverse("mygov-preview", args=[rec.upload_id]))
        self.enr.refresh_from_db()
        self.assertIsNone(self.enr.mygov_at)  # ko'rib chiqishdan oldin hech narsa o'zgarmaydi
        self.client.post(reverse("mygov-preview", args=[rec.upload_id]))
        self.enr.refresh_from_db()
        self.enr.student.refresh_from_db()
        self.assertIsNotNone(self.enr.mygov_at)
        self.assertEqual(self.enr.mygov_class_number, "101")
        self.assertEqual((self.enr.student.last_name, self.enr.student.first_name, self.enr.student.middle_name), ("Aliyev", "Vali", "Anvar O'g'li"))
        self.ext.refresh_from_db()
        self.assertEqual(self.ext.mygov_class_number, "102")
        page = self.client.get(reverse("mygov") + "?tab=red")
        self.assertContains(page, "NOMA&#x27;LUM ODAM")
        self.client.post(reverse("mygov-dismiss", args=[rec.pk]), {"reason": ""})
        rec.refresh_from_db()
        self.assertEqual(rec.status, MyGovRecord.Status.UNMATCHED)
        self.client.post(reverse("mygov-dismiss", args=[rec.pk]), {"reason": "Boshqa maktab xatosi, MyGov'ga xat yozildi"})
        rec.refresh_from_db()
        self.assertEqual(rec.status, MyGovRecord.Status.DISMISSED)

    def test_manager_cannot_open_mygov(self):
        self.client.force_login(self.k1)
        self.assertEqual(self.client.get(reverse("mygov")).status_code, 403)

    def test_instructor_comes_from_group_teacher(self):
        from apps.staff.models import Employee
        g = self.enr.group
        g.teacher = Employee.objects.create(full_name="Qodirov Bahodir", branch=g.branch, hired_on=date(2026, 1, 1), rate=1)
        g.save()
        up = mygov.create_preview(fileobj=SimpleUploadedFile("m.pdf", make_notice_pdf([
            ["ALIYEV VALI", "31234567890123", "AA1", "01-01-2000"], ["X Y", "51234567890123", "AA2", "01-01-2000"],
            ["Z W", "61234567890123", "AA3", "01-01-2000"]])), user=self.buh)
        mygov.apply_upload(upload=up, user=self.buh)
        self.client.force_login(self.buh)
        self.assertContains(self.client.get(reverse("mygov")), "Qodirov Bahodir")
