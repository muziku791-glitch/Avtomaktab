from django.contrib import admin
from django.urls import path

from apps.finance import views as finance_views

admin.site.site_header = "Avtomaktab boshqaruvi"
admin.site.site_title = "Avtomaktab"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/dashboard/", finance_views.dashboard_view, name="dashboard"),
    path("api/group-debts/", finance_views.group_debts_view, name="group-debts"),
]
