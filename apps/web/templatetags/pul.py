from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def pul(value):
    """4000000 → '4 000 000' (O'zbekistonda odatiy ko'rinish)."""
    if value in (None, ""):
        return "—"
    try:
        n = int(Decimal(value).quantize(Decimal(1)))
    except (InvalidOperation, TypeError, ValueError):
        return value
    return f"{n:,}".replace(",", " ")
