"""Отправка анкет в Google Формы (ответы сами попадают в таблицы, привязанные к формам)."""
import os
import re

import aiohttp
from dotenv import load_dotenv

load_dotenv()  # ID форм лежат в .env; bot.py импортирует этот модуль раньше своего load_dotenv()

FORM_OURS = os.environ.get("FORM_OURS", "form-ours-id")    # студенты КБТУ (ID формы из .env)
FORM_OTHER = os.environ.get("FORM_OTHER", "form-other-id")  # гости из вне (ID формы из .env)

# Варианты ответа «Школа» в форме КБТУ — должны совпадать с формой символ в символ
SCHOOLS = ["ШИТиИ", "ШЭиНГИ", "ШХИ", "БШ", "МШЭ", "ШГ", "ШМиЗТ", "ШПМ", "КМА", "ШП (школа права)"]
SCHOOL_ALIASES = {
    "шити": "ШИТиИ", "шитии": "ШИТиИ", "фит": "ШИТиИ",
    "шэнги": "ШЭиНГИ", "шэинги": "ШЭиНГИ",
    "шп": "ШП (школа права)", "школаправа": "ШП (школа права)", "шпшколаправа": "ШП (школа права)",
    "шмзт": "ШМиЗТ", "шмизт": "ШМиЗТ",
    "bs": "БШ", "бизнесшкола": "БШ", "кма": "КМА", "kma": "КМА",
}
for s in SCHOOLS:
    SCHOOL_ALIASES.setdefault(re.sub(r"[^a-zа-яё]", "", s.lower()), s)


def match_school(place: str) -> str:
    """Ищет школу КБТУ среди нераспознанных строк анкеты («ШХИ», «шити», «КБТУ, ШИТиИ»...)."""
    # сначала целиком («ШП (школа права)»), потом по частям («ШИТиИ ИТМ», «ШИТиИ,АИУ»)
    for part in [place, *re.split(r"[,;/()\s]+", place)]:
        key = re.sub(r"[^a-zа-яё]", "", part.lower())
        if key in SCHOOL_ALIASES:
            return SCHOOL_ALIASES[key]
    return ""


def year_option(course: str) -> str:
    if course in ("1", "2", "3", "4"):
        return course
    if course in ("5", "6", "7"):
        return "5 - 7"
    return ""


def build_payload(rec, seller: str) -> tuple[str, dict, list[str]]:
    """-> (id формы, поля для отправки, список того, чего не хватает)."""
    if rec["kind"] == "ours":
        school, year = match_school(rec["place"]), year_option(rec["course"])
        fields = {
            "entry.2092238618": rec["name"],
            "entry.1556369182": rec["student_id"],
            "entry.479301265": year,
            "entry.1753222212": school,
            "entry.588393791": rec["phone"],
            "entry.2109138769": rec["tg"],
            "entry.1019470511": seller,
        }
        required = {"ФИО": rec["name"], "курс (1–7)": year,
                    "школа (" + ", ".join(SCHOOLS) + ")": school,
                    "телефон": rec["phone"], "тг ник": rec["tg"]}
        form = FORM_OURS
    else:
        fields = {
            "entry.2092238618": rec["name"],
            "entry.1556369182": rec["iin"],
            "entry.479301265": rec["course"],
            "entry.1753222212": rec["place"],
            "entry.588393791": rec["phone"],
            "entry.2109138769": rec["tg"],
            "entry.1909835994": seller,
        }
        required = {"ФИО": rec["name"], "телефон": rec["phone"]}
        form = FORM_OTHER
    missing = [k for k, v in required.items() if not v]
    return form, fields, missing


async def submit(form_id: str, fields: dict) -> None:
    """Отправляет ответ в форму. Бросает исключение, если Google не принял."""
    url = f"https://docs.google.com/forms/d/e/{form_id}/formResponse"
    async with aiohttp.ClientSession(headers={"User-Agent": "Mozilla/5.0"}) as s:
        async with s.post(url, data=fields, timeout=aiohttp.ClientTimeout(total=20)) as r:
            body = await r.text()
            if r.status != 200:
                raise RuntimeError(f"Google Forms ответил {r.status} — форма не приняла данные")
            # если форма требует вход в Google, нас перекинет на страницу логина (тоже 200)
            if "accounts.google.com" in str(r.url) or "formResponse" not in str(r.url) and "viewform" not in str(r.url):
                raise RuntimeError(f"Форма требует вход в Google: {r.url}")
            # страница подтверждения не содержит полей ввода; если вернулась форма с полями — не записано
            if 'name="entry.' in body:
                raise RuntimeError("Форма вернула страницу с вопросами — ответ не записан")
