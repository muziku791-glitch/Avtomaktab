from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.finance import views as finance_views

admin.site.site_header = "Avtomaktab boshqaruvi"
admin.site.site_title = "Avtomaktab"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/dashboard/", finance_views.dashboard_view, name="api-dashboard"),
    path("api/group-debts/", finance_views.group_debts_view, name="group-debts"),
    path("", include("apps.web.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
