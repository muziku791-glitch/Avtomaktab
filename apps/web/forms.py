from django import forms

from apps.accounts.models import Branch
from apps.finance.models import CashAccount, ExpenseCategory, PaymentMethod, Supplier
from apps.students.models import Group, valid_pinfl

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _central_label(a):
    return "Markaziy kassa (naqd)" if a.kind == CashAccount.Kind.CENTRAL_CASH else f"Bank: {a}"


def _check_pinfl(value):
    value = (value or "").strip()
    if value and not valid_pinfl(value):
        raise forms.ValidationError("JSHSHIR 14 ta raqamdan iborat bo'lishi kerak.")
    return value


class EnrollForm(forms.Form):
    last_name = forms.CharField(label="Familiya", max_length=80)
    first_name = forms.CharField(label="Ism", max_length=80)
    middle_name = forms.CharField(label="Otasining ismi", max_length=80, required=False)
    phone = forms.CharField(label="Telefon", max_length=32, required=False)
    pinfl = forms.CharField(label="JSHSHIR", max_length=14, required=False)
    passport = forms.CharField(label="Pasport", max_length=20, required=False)
    birth_date = forms.DateField(label="Tug'ilgan sana", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    group = forms.ModelChoiceField(label="Guruh", queryset=Group.objects.none())
    contract_number = forms.CharField(label="Shartnoma raqami", max_length=40, required=False)
    contract_file = forms.FileField(label="Shartnoma (rasm yoki PDF)", required=False)
    price = forms.DecimalField(label="Shartnoma narxi (bo'sh bo'lsa guruh narxi)", required=False, min_value=0)
    discount = forms.DecimalField(label="Chegirma", required=False, min_value=0, initial=0)
    first_payment = forms.DecimalField(label="Birinchi to'lov", required=False, min_value=0)
    method = forms.ChoiceField(label="To'lov turi", choices=PaymentMethod.choices, initial=PaymentMethod.CASH)
    attachment = forms.FileField(label="Chek / topshiriqnoma (naqd bo'lmasa)", required=False)

    def __init__(self, *args, groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = groups if groups is not None else Group.objects.all()

    def clean_pinfl(self):
        return _check_pinfl(self.cleaned_data.get("pinfl"))

    def clean(self):
        data = super().clean()
        if data.get("first_payment") and data.get("method") != PaymentMethod.CASH and not data.get("attachment"):
            self.add_error("attachment", "Karta, terminal yoki o'tkazma uchun chek yoki topshiriqnoma biriktiring.")
        return data


class OldStudentForm(forms.Form):
    """Dastur ishga tushishidan oldin o'qiyotgan o'quvchi."""

    group = forms.ModelChoiceField(label="Guruh", queryset=Group.objects.none())
    last_name = forms.CharField(label="Familiya", max_length=80)
    first_name = forms.CharField(label="Ism", max_length=80)
    middle_name = forms.CharField(label="Otasining ismi", max_length=80, required=False)
    phone = forms.CharField(label="Telefon", max_length=32, required=False)
    price = forms.DecimalField(label="Shartnoma narxi (bo'sh bo'lsa guruh narxi)", required=False, min_value=0)
    discount = forms.DecimalField(label="Chegirma", required=False, min_value=0)
    paid = forms.DecimalField(label="Shu kungacha to'lagani", required=False, min_value=0,
                              help_text="Bu pul kassaga tushmaydi, faqat qarzini kamaytiradi.")
    date = forms.DateField(label="Shartnoma sanasi (bo'sh bo'lsa guruh boshlangan kun)", required=False, widget=DATE)
    contract_number = forms.CharField(label="Shartnoma raqami", max_length=40, required=False)
    pinfl = forms.CharField(label="JSHSHIR", max_length=14, required=False)
    passport = forms.CharField(label="Pasport", max_length=20, required=False)
    birth_date = forms.DateField(label="Tug'ilgan sana", required=False, widget=DATE)

    def __init__(self, *args, groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = groups

    def clean_pinfl(self):
        return _check_pinfl(self.cleaned_data.get("pinfl"))


class PaymentForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    method = forms.ChoiceField(label="To'lov turi", choices=PaymentMethod.choices, initial=PaymentMethod.CASH)
    receipt_number = forms.CharField(label="Chek raqami", required=False)
    attachment = forms.FileField(label="Chek / topshiriqnoma (naqd bo'lmasa)", required=False)

    def clean(self):
        data = super().clean()
        if data.get("method") != PaymentMethod.CASH and not data.get("attachment"):
            self.add_error("attachment", "Karta, terminal yoki o'tkazma uchun chek yoki topshiriqnoma biriktiring.")
        return data


class GroupTransferForm(forms.Form):
    new_group = forms.ModelChoiceField(label="Yangi guruh", queryset=Group.objects.none())

    def __init__(self, *args, groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_group"].queryset = groups if groups is not None else Group.objects.all()


class RefundForm(forms.Form):
    amount = forms.DecimalField(label="Qaytariladigan summa", min_value=1)
    reason = forms.CharField(label="Sabab", max_length=255)


class HandoverForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    courier = forms.CharField(label="Kim olib boradi", max_length=120, required=False)


class ExpenseRequestForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    category = forms.ModelChoiceField(label="Xarajat turi", queryset=ExpenseCategory.objects.all(), required=False)
    purpose = forms.CharField(label="Maqsad", max_length=255)


class ExpenseForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    category = forms.ModelChoiceField(label="Xarajat turi", queryset=ExpenseCategory.objects.all(), required=False)
    supplier = forms.ModelChoiceField(label="Tashqi xizmatchi", queryset=Supplier.objects.all(), required=False)
    comment = forms.CharField(label="Izoh", max_length=255, required=False)
    receipt = forms.FileField(label="Chek rasmi", required=False)

    def __init__(self, *args, accounts=None, **kwargs):
        """accounts — markaz xodimi uchun: pul qayerdan to'lanadi (markaziy kassa yoki bank hisobi)."""
        super().__init__(*args, **kwargs)
        if accounts is None:
            return
        extra = {
            "account": forms.ModelChoiceField(label="Qayerdan to'lanadi", queryset=accounts, empty_label=None),
            "for_branch": forms.ModelChoiceField(label="Qaysi filial uchun (umumiy bo'lsa bo'sh qoldiring)", required=False,
                                                 queryset=Branch.objects.filter(is_central=False, is_active=True)),
        }
        extra["account"].label_from_instance = _central_label
        self.fields = {**extra, **self.fields}


class StudentDocsForm(forms.Form):
    """Buxgalter kamchilik topganda menejer o'quvchi ma'lumotini tuzatadi."""

    last_name = forms.CharField(label="Familiya", max_length=80)
    first_name = forms.CharField(label="Ism", max_length=80)
    middle_name = forms.CharField(label="Otasining ismi", max_length=80, required=False)
    pinfl = forms.CharField(label="JSHSHIR", max_length=14, required=False)
    passport = forms.CharField(label="Pasport", max_length=20, required=False)
    birth_date = forms.DateField(label="Tug'ilgan sana", required=False, widget=DATE)
    contract_number = forms.CharField(label="Shartnoma raqami", max_length=40, required=False)
    contract_file = forms.FileField(label="Shartnoma fayli (yangisi)", required=False)

    def clean_pinfl(self):
        return _check_pinfl(self.cleaned_data.get("pinfl"))


class SendMoneyForm(forms.Form):
    """Savdo pulini markaziy kassaga yoki inkassatsiya bilan bank hisobiga yuborish."""

    destination = forms.ChoiceField(label="Qayerga")
    amount = forms.DecimalField(label="Summa", min_value=1)
    courier = forms.CharField(label="Kim olib boradi / inkassator", max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        banks = CashAccount.objects.filter(kind=CashAccount.Kind.CENTRAL_BANK).order_by("id")
        self.fields["destination"].choices = [("central", "Markaziy kassaga (naqd)")] + [
            (f"bank:{b.pk}", f"Inkassatsiya: {b}") for b in banks]


class ReturnForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    courier = forms.CharField(label="Kim olib boradi", max_length=120, required=False)
    comment = forms.CharField(label="Izoh", max_length=255, required=False)


class DepositForm(forms.Form):
    branch = forms.ModelChoiceField(label="Filial", queryset=Branch.objects.filter(is_central=False, is_active=True))
    amount = forms.DecimalField(label="Summa", min_value=1)
    comment = forms.CharField(label="Izoh", max_length=255, required=False, initial="Oylik xarajat puli")


class BankMoveForm(forms.Form):
    """Markaziy kassa ↔ bank hisobi."""

    bank = forms.ModelChoiceField(label="Bank hisobi", queryset=CashAccount.objects.filter(kind=CashAccount.Kind.CENTRAL_BANK).order_by("id"))
    amount = forms.DecimalField(label="Summa", min_value=1)
    courier = forms.CharField(label="Kim olib boradi", max_length=120, required=False)
    comment = forms.CharField(label="Izoh", max_length=255, required=False)


class CashbookFilter(forms.Form):
    account = forms.ModelChoiceField(label="Kassa", queryset=CashAccount.objects.none(), required=False, empty_label="Ikkala kassa")
    date_from = forms.DateField(label="Sanadan", widget=DATE, required=False)
    date_to = forms.DateField(label="Sanagacha", widget=DATE, required=False)
    category = forms.ModelChoiceField(label="Xarajat turi", queryset=ExpenseCategory.objects.all(), required=False, empty_label="Hammasi")

    def __init__(self, *args, accounts=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = accounts
        self.fields["account"].label_from_instance = (
            lambda a: str(a) if a.kind == CashAccount.Kind.CENTRAL_BANK else f"{a.branch} — {a.get_kind_display()}")


class MyGovUploadForm(forms.Form):
    file = forms.FileField(label="MyGov PDF fayli")

    def clean_file(self):
        f = self.cleaned_data["file"]
        if not f.name.lower().endswith(".pdf"):
            raise forms.ValidationError("Faqat PDF fayl.")
        return f


class SupplierBillForm(forms.Form):
    supplier = forms.ModelChoiceField(label="Kimga qarzmiz", queryset=Supplier.objects.all())
    amount = forms.DecimalField(label="Summa", min_value=1)
    date = forms.DateField(label="Sana", widget=DATE)
    due_date = forms.DateField(label="To'lov muddati", widget=DATE, required=False)
    branch = forms.ModelChoiceField(label="Filial", queryset=Branch.objects.all(), required=False)
    comment = forms.CharField(label="Izoh", max_length=255, required=False)


class ExternalStudentForm(forms.Form):
    last_name = forms.CharField(label="Familiya", max_length=80)
    first_name = forms.CharField(label="Ism", max_length=80)
    middle_name = forms.CharField(label="Otasining ismi", max_length=80, required=False)
    pinfl = forms.CharField(label="JSHSHIR", max_length=14)
    passport = forms.CharField(label="Pasport", max_length=20, required=False)
    birth_date = forms.DateField(label="Tug'ilgan sana", widget=DATE, required=False)
    category = forms.CharField(label="Toifa", max_length=8, required=False, initial="B")
    price = forms.DecimalField(label="Narx (bo'sh bo'lsa maktab narxi)", required=False, min_value=0)

    def clean_pinfl(self):
        value = _check_pinfl(self.cleaned_data.get("pinfl"))
        if not value:
            raise forms.ValidationError("JSHSHIR kiriting.")
        return value


class SchoolPaymentForm(forms.Form):
    amount = forms.DecimalField(label="Summa", min_value=1)
    account = forms.ModelChoiceField(label="Qayerga tushdi", queryset=CashAccount.objects.none())
    date = forms.DateField(label="Sana", widget=DATE)
    comment = forms.CharField(label="Izoh", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = CashAccount.objects.filter(branch__is_central=True, kind__in=[CashAccount.Kind.CENTRAL_CASH, CashAccount.Kind.CENTRAL_BANK]).order_by("kind", "id")
        self.fields["account"].queryset = qs
        self.fields["account"].label_from_instance = _central_label
