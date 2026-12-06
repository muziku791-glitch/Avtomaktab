from django.contrib import admin

from .models import (
    CashAccount, CashTransfer, Expense, ExpenseCategory, ExpenseRequest, LedgerEntry,
    Payment, PaymentAttachment, Refund, Supplier, SupplierBill,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Pul hujjatlari admin orqali o'zgartirilmaydi: faqat services.py orqali."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CashAccount)
class CashAccountAdmin(admin.ModelAdmin):
    list_display = ("__str__", "branch", "kind", "balance")


@admin.register(LedgerEntry)
class LedgerEntryAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "account", "amount", "doc_type", "doc_id", "created_by")
    list_filter = ("account",)


class AttachmentInline(admin.TabularInline):
    model = PaymentAttachment
    extra = 0


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "enrollment", "amount", "method", "status", "branch")
    list_filter = ("status", "method", "branch")
    inlines = [AttachmentInline]


@admin.register(CashTransfer)
class CashTransferAdmin(ReadOnlyAdmin):
    list_display = ("sent_at", "kind", "from_account", "to_account", "amount", "status")
    list_filter = ("kind", "status")


@admin.register(ExpenseRequest)
class ExpenseRequestAdmin(ReadOnlyAdmin):
    list_display = ("requested_at", "branch", "amount", "purpose", "status")
    list_filter = ("status", "branch")


@admin.register(Expense)
class ExpenseAdmin(ReadOnlyAdmin):
    list_display = ("date", "account", "category", "supplier", "amount")


@admin.register(Refund)
class RefundAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "enrollment", "requested_amount", "approved_amount", "status")


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "service", "phone", "debt")


admin.site.register(SupplierBill)
admin.site.register(ExpenseCategory)
