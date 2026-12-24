"""Summani o'zbekcha so'z bilan yozish (chek uchun)."""

ONES = ["", "bir", "ikki", "uch", "to'rt", "besh", "olti", "yetti", "sakkiz", "to'qqiz"]
TENS = ["", "o'n", "yigirma", "o'ttiz", "qirq", "ellik", "oltmish", "yetmish", "sakson", "to'qson"]
SCALES = ["", "ming", "million", "milliard", "trillion"]


def number_words(n: int) -> str:
    if n == 0:
        return "nol"
    parts, scale = [], 0
    while n:
        n, chunk = divmod(n, 1000)
        if chunk:
            h, rest = divmod(chunk, 100)
            t, o = divmod(rest, 10)
            words = ([ONES[h], "yuz"] if h else []) + [TENS[t], ONES[o], SCALES[scale]]
            parts.insert(0, " ".join(w for w in words if w))
        scale += 1
    return " ".join(parts)


def money_words(amount) -> str:
    return f"{number_words(int(amount))} so'm".capitalize()
