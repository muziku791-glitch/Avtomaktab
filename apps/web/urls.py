from django.contrib.auth import views as auth_views
from django.urls import path

from . import settings_views as sv
from . import accounting as acc
from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("boshlash/", sv.first_run, name="first-run"),
    path("kirish/", sv.LoginView.as_view(), name="login"),
    path("chiqish/", auth_views.LogoutView.as_view(), name="logout"),
    path("ruxsat-yoq/", views.no_access, name="no-access"),
    path("oquvchilar/", views.students, name="students"),
    path("oquvchilar/yangi/", views.enroll, name="enroll"),
    path("tolov-olish/", views.pay_search, name="pay-search"),
    path("oquvchilar/eski/", views.old_student, name="old-student"),
    path("tolov/<int:pk>/chek/", views.receipt, name="receipt"),
    path("shartnoma/<int:pk>/", views.enrollment, name="enrollment"),
    path("kassalar/", views.cash, name="cash"),
    path("otkazma/<int:pk>/", views.transfer_action, name="transfer-action"),
    path("tolov/<int:pk>/", views.payment_action, name="payment-action"),
    path("xarajatlar/", views.expenses, name="expenses"),
    path("xarajat-sorovi/<int:pk>/", views.expense_action, name="expense-action"),
    path("xarajat/<int:pk>/", views.spend_action, name="spend-action"),
    path("markaz/", views.central_home, name="central-home"),
    path("filial/", acc.branch_home, name="branch-home"),
    path("kassa-daftari/", acc.cashbook_view, name="cashbook"),
    path("buxgalter/", acc.accounting_home, name="accounting"),
    path("buxgalter/oquvchilar/", acc.review_queue, name="review-queue"),
    path("buxgalter/oquvchi/<int:pk>/", acc.review_action, name="review-action"),
    path("mygov/", acc.mygov_page, name="mygov"),
    path("mygov/<int:pk>/", acc.mygov_preview, name="mygov-preview"),
    path("mygov/qator/<int:pk>/olib-tashlash/", acc.mygov_dismiss, name="mygov-dismiss"),
    path("haq-qarz/", acc.receivables, name="receivables"),
    path("tashqi-maktab/<int:pk>/", acc.school_detail, name="school-detail"),
    path("qaytarish/<int:pk>/", views.refund_action, name="refund-action"),
    path("tabel/", views.timesheet, name="timesheet"),
    path("sozlamalar/", sv.settings_home, name="settings"),
    path("sozlamalar/boshlangich-qoldiq/", views.opening_balances, name="opening-balances"),
    path("sozlamalar/import/", views.imports, name="imports"),
    path("sozlamalar/test-malumotlari/", sv.demo_data, name="demo-data"),
    path("sozlamalar/import/shablon/<str:kind>/", views.import_template, name="import-template"),
    path("sozlamalar/<slug:slug>/", sv.section_list, name="settings-section"),
    path("sozlamalar/<slug:slug>/yangi/", sv.section_edit, name="settings-add"),
    path("sozlamalar/<slug:slug>/<int:pk>/", sv.section_edit, name="settings-edit"),
    path("sozlamalar/<slug:slug>/<int:pk>/ochirish/", sv.section_delete, name="settings-delete"),
]
