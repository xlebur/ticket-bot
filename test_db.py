"""Проверка: анкеты из примеров -> поля Google Форм (без реальной отправки)."""
import asyncio
import os
import tempfile
from types import SimpleNamespace as S

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
import bot  # noqa: E402
import forms  # noqa: E402
from forms import FORM_OTHER, FORM_OURS, build_payload  # noqa: E402
from parsing import parse_sale  # noqa: E402
from test_parsing import OURS  # noqa: E402

OTHER = "Иванов Иван\n000101500069\n2 курс\nМуит\n+77000000825\nguest_test"

form, f, missing = build_payload(parse_sale(OURS), "Омар")
assert form == FORM_OURS and not missing
assert f == {"entry.2092238618": "Асан Тестов", "entry.1556369182": "26B000113",
             "entry.479301265": "1", "entry.1753222212": "ШХИ", "entry.588393791": "+77000000630",
             "entry.2109138769": "@asan_test", "entry.1019470511": "Омар"}, f

form, f, missing = build_payload(parse_sale(OTHER), "Омар")
assert form == FORM_OTHER and not missing and f["entry.1556369182"] == "000101500069"
assert f["entry.1909835994"] == "Омар" and f["entry.1753222212"] == "Муит"

# гость без ФИО (как в первом примере) — форма требует ФИО
_, _, missing = build_payload(parse_sale("000101500069\n2 курс\nМуит\n+77000000825\nguest_test"), "Омар")
assert missing == ["ФИО"], missing
# школа в другом написании / неизвестная
assert forms.match_school("шити") == "ШИТиИ" and forms.match_school("КБТУ, ШП") == "ШП (школа права)"
_, _, missing = build_payload(parse_sale(OURS.replace("ШХИ", "Абвгд")), "Омар")
assert len(missing) == 1 and missing[0].startswith("школа")

# полный цикл с подменённой отправкой
sent = []


async def fake_submit(form_id, fields):
    sent.append((form_id, fields))


bot.submit = fake_submit
m = S(chat=S(id=-100), message_id=1, from_user=S(id=5, full_name="Омар"))
rid = bot.save(m, parse_sale(OURS), OURS)
assert asyncio.run(bot.send_to_form(rid)) and len(sent) == 1
assert bot.db.execute("SELECT form_sent FROM sales WHERE id=?", (rid,)).fetchone()[0] == 1
assert asyncio.run(bot.send_to_form(rid)) and len(sent) == 1  # повторно не отправляет
print("forms OK")
