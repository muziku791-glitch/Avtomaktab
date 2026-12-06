from django import forms

from apps.finance.models import ExpenseCategory, PaymentMethod, Supplier
from apps.students.models import Group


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
    price = forms.DecimalField(label="Shartnoma narxi (bo'sh bo'lsa guruh narxi)", required=False, min_value=0)
    discount = forms.DecimalField(label="Chegirma", required=False, min_value=0, initial=0)
    first_payment = forms.DecimalField(label="Birinchi to'lov", required=False, min_value=0)
    method = forms.ChoiceField(label="To'lov turi", choices=PaymentMethod.choices, initial=PaymentMethod.CASH)
    attachment = forms.FileField(label="Chek / topshiriqnoma (naqd bo'lmasa)", required=False)

    def __init__(self, *args, groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group"].queryset = groups if groups is not None else Group.objects.all()

    def clean(self):
        data = super().clean()
        if data.get("first_payment") and data.get("method") != PaymentMethod.CASH and not data.get("attachment"):
            self.add_error("attachment", "Karta, terminal yoki o'tkazma uchun chek yoki topshiriqnoma biriktiring.")
        return data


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
