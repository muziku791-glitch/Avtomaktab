"""Claude murojaat qiladigan manzil: /claude/mcp (MCP, Streamable HTTP, holatsiz JSON javoblar)."""

import json
import logging
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from apps.accounts.models import DemoDataset

from .models import CallLog
from .oauth import connection_for, enabled_only, unauthorized
from .tools import TOOLS, allowed

log = logging.getLogger(__name__)
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
INSTRUCTIONS = (
    "Imkon avtomaktabi boshqaruv dasturi. Foydalanuvchi bilan sodda o'zbek tilida (lotin) gaplashing. Summalar so'mda. "
    "Ishni 'umumiy_holat'dan boshlang. Yozishdan oldin foydalanuvchi aytgan ma'lumotni yozing, o'zingizdan qo'shmang. "
    "test_rejimi true bo'lsa, haqiqiy ma'lumot kiritmang: test tozalanganda u ham o'chadi. "
    "Tasdiqlash, pul qaytarish, o'chirish, login va parollar bu yerda yo'q: ular dasturning o'zida qilinadi."
)


class Encoder(DjangoJSONEncoder):
    def default(self, o):
        from decimal import Decimal
        if isinstance(o, Decimal):
            return int(o) if o == o.to_integral_value() else float(o)
        return o.isoformat() if isinstance(o, date) else super().default(o)


def _reply(rid, result=None, error=None):
    body = {"jsonrpc": "2.0", "id": rid, **({"error": error} if error else {"result": result})}
    r = JsonResponse(body, encoder=Encoder, json_dumps_params={"ensure_ascii": False})
    r["Cache-Control"] = "no-store"
    return r


@csrf_exempt
@enabled_only
def endpoint(request):
    origin = request.headers.get("Origin")
    if origin and origin not in ("https://claude.ai", "https://claude.com"):
        return HttpResponse(status=403)
    connection = connection_for(request)
    if connection is None:
        return unauthorized(request)
    if request.method != "POST":
        return HttpResponse(status=405, headers={"Allow": "POST"})
    try:
        msg = json.loads(request.body)
    except ValueError:
        return _reply(None, error={"code": -32700, "message": "JSON xato"})
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return _reply(None, error={"code": -32600, "message": "So'rov noto'g'ri"})
    if "id" not in msg:
        return HttpResponse(status=202)
    rid, method, params = msg["id"], msg["method"], msg.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _reply(rid, {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                            "serverInfo": {"name": "imkon-avtomaktabi", "title": "Imkon avtomaktabi", "version": "1.0"}, "instructions": INSTRUCTIONS})
    if method == "ping":
        return _reply(rid, {})
    if method == "tools/list":
        return _reply(rid, {"tools": [t["spec"] for t in TOOLS.values() if allowed(connection.user, t)]})
    if method == "tools/call":
        t = TOOLS.get(params.get("name"))
        if t is None or not allowed(connection.user, t):
            return _reply(rid, error={"code": -32602, "message": "Bunday amal yo'q yoki huquq yetmaydi"})
        return _reply(rid, run(connection.user, params["name"], t, params.get("arguments") or {}))
    return _reply(rid, error={"code": -32601, "message": "Noma'lum usul"})


def _check(schema, args):
    if not isinstance(args, dict):
        raise ValidationError("Ma'lumot noto'g'ri ko'rinishda.")
    unknown, missing = set(args) - set(schema["properties"]), [k for k in schema["required"] if args.get(k) in (None, "", [])]
    if unknown:
        raise ValidationError(f"Noma'lum maydon: {', '.join(sorted(unknown))}")
    if missing:
        raise ValidationError(f"Yetishmayapti: {', '.join(missing)}")
    types = {"string": (str, int), "number": (int, float, str), "integer": int, "boolean": bool, "array": list}
    for k, v in args.items():
        kind = schema["properties"][k]["type"]
        if v is not None and (not isinstance(v, types[kind]) or (isinstance(v, bool) and kind != "boolean")):
            raise ValidationError(f"{k}: noto'g'ri turdagi qiymat.")
        if kind == "array":
            for item in v or []:
                _check(schema["properties"][k]["items"], item)


def run(user, name, t, args):
    ok = True
    try:
        with transaction.atomic():
            _check(t["spec"]["inputSchema"], args)
            result = t["fn"](user, args)
            if t["write"] and DemoDataset.objects.exists():
                result = {**result, "ogohlantirish": "Dastur test rejimida: test ma'lumotlari o'chirilganda bu yozuv ham o'chadi."}
            body = json.dumps(result, cls=Encoder, ensure_ascii=False)
    except ValidationError as e:
        ok, body = False, "\n".join(e.messages)
    except PermissionDenied as e:
        ok, body = False, str(e) or "Bu amal uchun huquq yo'q."
    except Exception:
        log.exception("Claude amali bajarilmadi: %s", name)
        ok, body = False, "Dasturda kutilmagan xato. Hech narsa yozilmadi."
    if t["write"] or not ok:
        # Jurnalga faqat natija yoziladi: kiritilgan pasport va JSHSHIR tushmaydi.
        CallLog.objects.create(user=user, tool=t["spec"]["title"][:60], ok=ok, summary=body.replace("\n", " ")[:300])
    return {"content": [{"type": "text", "text": body}], "isError": not ok}
