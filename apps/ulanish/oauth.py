"""Claude'ga ruxsat berish (OAuth 2.1, PKCE).

Kalit yoki parol chatga yozilmaydi: xodim shu saytda o'z logini bilan kiradi va "Ruxsat berish"ni bosadi.
Hammasi CLAUDE_ULANISH=1 bo'lsagina ishlaydi; o'zgaruvchi o'chirilsa barcha manzillar 404 qaytaradi.
"""

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import DemoDataset

from .models import AuthCode, Connection

CLIENT_ID = "claude"
# Faqat Claude'ning rasmiy manziliga qaytaramiz: boshqa sayt ruxsat so'rab kod ola olmaydi.
REDIRECTS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
MCP_PATH = "/claude/mcp"
CODE_TTL, ACCESS_TTL, REFRESH_TTL = timedelta(minutes=5), timedelta(hours=1), timedelta(days=30)


def enabled_only(view):
    @wraps(view)
    def inner(*args, **kwargs):
        if not settings.CLAUDE_ULANISH:
            raise Http404
        return view(*args, **kwargs)
    return inner


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def base_url(request) -> str:
    return request.build_absolute_uri("/").rstrip("/")


def mcp_url(request) -> str:
    return base_url(request) + MCP_PATH


def may_connect(user) -> bool:
    """Faqat direktor va bosh buxgalter; test loginlarining paroli hammaga ma'lum, ularga ruxsat yo'q."""
    if not user.is_active or not (user.can("settings") or user.can("accounting")):
        return False
    demo = DemoDataset.objects.first()
    return not (demo and user.username in demo.usernames)


def _json(data, status=200):
    r = JsonResponse(data, status=status)
    r["Cache-Control"] = "no-store"
    return r


@enabled_only
@require_GET
def resource_metadata(request):
    return _json({"resource": mcp_url(request), "authorization_servers": [base_url(request)], "bearer_methods_supported": ["header"]})


@enabled_only
@require_GET
def server_metadata(request):
    b = base_url(request)
    return _json({
        "issuer": b, "authorization_endpoint": b + "/claude/ruxsat", "token_endpoint": b + "/claude/token",
        "registration_endpoint": b + "/claude/register", "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
    })


@csrf_exempt
@enabled_only
@require_POST
def register(request):
    """Hech narsa saqlanmaydi: mijoz bitta (Claude), qaytish manzili esa qat'iy ro'yxatdan."""
    try:
        uris = json.loads(request.body).get("redirect_uris")
    except (ValueError, AttributeError):
        uris = None
    if not isinstance(uris, list) or not uris or any(u not in REDIRECTS for u in uris):
        return _json({"error": "invalid_redirect_uri"}, 400)
    return _json({"client_id": CLIENT_ID, "client_name": "Claude", "redirect_uris": uris, "token_endpoint_auth_method": "none",
                  "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}, 201)


@enabled_only
@login_required
@require_http_methods(["GET", "POST"])
def authorize(request):
    p = request.GET
    uri, state = p.get("redirect_uri", ""), p.get("state", "")
    if p.get("client_id") != CLIENT_ID or uri not in REDIRECTS:
        return render(request, "ulanish/authorize.html", {"error": "So'rov Claude'dan emas yoki buzilgan. Ulanishni Claude ichidan qaytadan boshlang."}, status=400)

    def back(**extra):
        return redirect(f"{uri}?{urlencode({**extra, **({'state': state} if state else {})})}")

    if p.get("response_type") != "code":
        return back(error="unsupported_response_type")
    if p.get("code_challenge_method") != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", p.get("code_challenge", "")):
        return back(error="invalid_request")
    if p.get("resource") and p["resource"].rstrip("/") != mcp_url(request):
        return back(error="invalid_target")
    if not may_connect(request.user):
        return render(request, "ulanish/authorize.html", {
            "error": "Bu login bilan Claude'ni ulab bo'lmaydi. Direktor yoki bosh buxgalterning haqiqiy logini bilan kiring (test loginlari ham bo'lmaydi)."}, status=403)
    if request.method == "GET":
        return render(request, "ulanish/authorize.html", {})
    if request.POST.get("decision") != "allow":
        return back(error="access_denied")
    code = secrets.token_urlsafe(32)
    AuthCode.objects.filter(expires_at__lt=timezone.now()).delete()
    AuthCode.objects.create(code_hash=digest(code), user=request.user, redirect_uri=uri, challenge=p["code_challenge"],
                            expires_at=timezone.now() + CODE_TTL)
    return back(code=code)


def _issue(connection: Connection):
    access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), timezone.now()
    connection.access_hash, connection.refresh_hash = digest(access), digest(refresh)
    connection.access_expires, connection.refresh_expires = now + ACCESS_TTL, now + REFRESH_TTL
    connection.save()
    return _json({"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()), "refresh_token": refresh})


@csrf_exempt
@enabled_only
@require_POST
@transaction.atomic
def token(request):
    p, bad = request.POST, _json({"error": "invalid_grant"}, 400)
    if p.get("grant_type") == "authorization_code":
        row = AuthCode.objects.select_for_update().filter(code_hash=digest(p.get("code", ""))).select_related("user").first()
        if row is None:
            return bad
        row.delete()  # kod bir martalik, xato urinishda ham kuyadi
        proof = base64.urlsafe_b64encode(hashlib.sha256(p.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
        if (row.expires_at < timezone.now() or p.get("redirect_uri") != row.redirect_uri
                or not secrets.compare_digest(proof, row.challenge) or not may_connect(row.user)):
            return bad
        return _issue(Connection(user=row.user))
    if p.get("grant_type") == "refresh_token":
        row = Connection.objects.select_for_update().filter(refresh_hash=digest(p.get("refresh_token", ""))).select_related("user").first()
        if row is None or row.refresh_expires < timezone.now() or not may_connect(row.user):
            return bad
        return _issue(row)
    return _json({"error": "unsupported_grant_type"}, 400)


def connection_for(request) -> Connection | None:
    kind, _, value = request.headers.get("Authorization", "").partition(" ")
    if kind.lower() != "bearer" or not value:
        return None
    row = Connection.objects.select_related("user__role", "user__branch").filter(access_hash=digest(value.strip())).first()
    if row is None or row.access_expires < timezone.now() or not may_connect(row.user):
        return None
    Connection.objects.filter(pk=row.pk).update(last_used=timezone.now())
    return row


def unauthorized(request):
    r = HttpResponse(status=401)
    r["WWW-Authenticate"] = f'Bearer resource_metadata="{base_url(request)}/.well-known/oauth-protected-resource{MCP_PATH}"'
    return r
