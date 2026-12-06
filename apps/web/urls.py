from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("kirish/", auth_views.LoginView.as_view(), name="login"),
    path("chiqish/", auth_views.LogoutView.as_view(), name="logout"),
    path("oquvchilar/", views.students, name="students"),
    path("oquvchilar/yangi/", views.enroll, name="enroll"),
    path("shartnoma/<int:pk>/", views.enrollment, name="enrollment"),
    path("kassalar/", views.cash, name="cash"),
    path("otkazma/<int:pk>/", views.transfer_action, name="transfer-action"),
    path("tolov/<int:pk>/", views.payment_action, name="payment-action"),
    path("xarajatlar/", views.expenses, name="expenses"),
    path("xarajat-sorovi/<int:pk>/", views.expense_action, name="expense-action"),
    path("qaytarish/<int:pk>/", views.refund_action, name="refund-action"),
    path("sozlamalar/import/", views.imports, name="imports"),
    path("sozlamalar/import/shablon/<str:kind>/", views.import_template, name="import-template"),
]
