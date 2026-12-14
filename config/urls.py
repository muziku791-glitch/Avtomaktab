from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

from apps.finance import views as finance_views
from apps.web import views as web_views

admin.site.site_header = "Imkon avtomaktabi: texnik panel"
admin.site.site_title = "Imkon avtomaktabi"

urlpatterns = [
    # Kundalik ish va sozlamalar ilovaning o'zida (/sozlamalar/). Django admin faqat texnik xizmat uchun.
    path("tizim-admin/", admin.site.urls),
    re_path(r"^admin(?:/.*)?$", web_views.admin_redirect),
    path("api/dashboard/", finance_views.dashboard_view, name="api-dashboard"),
    path("api/group-debts/", finance_views.group_debts_view, name="group-debts"),
    path("", include("apps.web.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
