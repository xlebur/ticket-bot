"""Разбор сообщения с данными студента.

Наш вуз (есть студенческий ID):      Другой вуз (есть ИИН):
    Асан Тестов                          000101500069
    26B000113                            2 курс
    1 курс                               Муит
    ШХИ                                  +77000000825
    +77000000630                         guest_test
    @asan_test

Порядок строк не важен: каждая строка распознаётся по виду.
"""
import re

STUDENT_ID_RE = re.compile(r"^\d{2}[A-Za-zА-Яа-я]{1,2}\d{5,7}$")   # 26B000113
IIN_RE = re.compile(r"^\d{12}$")                                      # 000101500069
PHONE_RE = re.compile(r"^\+?[78]\d{10}$")                             # +77000000630 / 87000000630
COURSE_RE = re.compile(r"^(?:(\d)\s*-?\s*(?:й\s*)?курс\w*|курс\s*[:\-]?\s*(\d)|([1-7]))$", re.IGNORECASE)
# русские буквы, похожие на латинские, в Student ID (25В000365 -> 25B000365)
LOOKALIKE = str.maketrans("АВЕКМНОРСТХаеорсх", "ABEKMHOPCTXaeopcx")
TG_AT_RE = re.compile(r"^@[A-Za-z0-9_]{4,32}$")
TG_BARE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
QTY_RE = re.compile(r"^(\d{1,2})\s*(?:билет\w*|шт\.?)$|^(?:кол-?во|количество|билет\w*)\s*[:\-–=]?\s*(\d{1,2})$",
                    re.IGNORECASE)
NAME_WORD_RE = re.compile(r"^[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі'\-]{2,}$")
LABEL_RE = re.compile(r"^(?:фио|имя|id|айди|иин|школа|факультет|вуз|уник|универ\w*|"
                      r"тел\w*|номер|телеграм|tg|telegram)\s*[:\-–]\s*", re.IGNORECASE)


NO_TG_RE = re.compile(r"^(?:(?:тг|tg|телеграм\w*|telegram|ник)\s*[:\-–]?\s*(?:нет|жоқ|-+)|нет\s+(?:тг|tg|телеграм\w*))$",
                      re.IGNORECASE)


# Невидимые символы, которые прилетают при копировании из заметок/других приложений
INVISIBLE_RE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿­]")


def clean(text: str) -> str:
    text = INVISIBLE_RE.sub("", text)
    return text.replace(" ", " ").replace(" ", " ").replace(" ", " ")


def _is_name(line: str) -> bool:
    words = line.split()
    return 2 <= len(words) <= 4 and all(NAME_WORD_RE.match(w) and w[0].isupper() for w in words)


def parse_sale(text: str | None) -> dict | None:
    """Возвращает dict или None, если сообщение не похоже на данные студента.

    Ключи: kind ("ours"|"other"|"incomplete"), name, student_id, iin, course,
           place (школа для наших / вуз для других), phone, tg, qty, key (для поиска дублей).
    """
    if not text:
        return None
    text = clean(text)
    if not text.strip() or text.strip().startswith("/"):
        return None

    r = dict(name="", student_id="", iin="", course="", place="", phone="", tg="", qty=1)
    rest = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if NO_TG_RE.match(line):  # «Тг нет», «нет тг» — ника нет
            continue
        line = LABEL_RE.sub("", line).strip()
        compact = re.sub(r"[\s\-()]", "", line)
        if not r["student_id"] and STUDENT_ID_RE.match(compact):
            r["student_id"] = compact.translate(LOOKALIKE).upper()
        elif not r["iin"] and IIN_RE.match(compact):
            r["iin"] = compact
        elif not r["phone"] and PHONE_RE.match(compact):
            r["phone"] = "+7" + compact[-10:]
        elif not r["course"] and (m := COURSE_RE.match(line)):
            r["course"] = m.group(1) or m.group(2) or m.group(3)
        elif not r["tg"] and TG_AT_RE.match(line):
            r["tg"] = line
        elif m := QTY_RE.match(line):
            r["qty"] = int(m.group(1) or m.group(2))
        elif not r["name"] and _is_name(line):
            r["name"] = line
        else:
            rest.append(line)

    # Telegram без @ — последняя «латинская» строка из нераспознанных
    if not r["tg"]:
        for i in range(len(rest) - 1, -1, -1):
            if TG_BARE_RE.match(rest[i]):
                r["tg"] = "@" + rest.pop(i)
                break
    r["place"] = ", ".join(rest)

    if r["student_id"]:
        r["kind"], r["key"] = "ours", "id:" + r["student_id"]
    elif r["iin"]:
        r["kind"], r["key"] = "other", "iin:" + r["iin"]
    else:
        # Похоже на анкету (есть телефон/курс), но нет ни ID, ни ИИН — сообщим продавцу
        filled = sum(bool(r[k]) for k in ("name", "course", "phone", "tg"))
        if filled >= 2:
            r["kind"], r["key"] = "incomplete", ""
            return r
        return None
    if not 1 <= r["qty"] <= 50:
        r["qty"] = 1
    return r


def label(rec) -> str:
    """Как показывать студента в сообщениях бота."""
    return rec["name"] or (f"ИИН {rec['iin']}" if rec["iin"] else rec["student_id"])
