"""Импорт старых анкет из экспорта чата Telegram Desktop (result.json).

    python import_history.py путь\\к\\result.json                 — проверка: что будет засчитано (ничего не меняет)
    python import_history.py путь\\к\\result.json --apply         — засчитать в боте (без отправки в формы)
    python import_history.py путь\\к\\result.json --apply --forms — засчитать и отправить в Google Формы
    --since 2026-11-01  — брать сообщения только с этой даты
"""
import argparse
import asyncio
import json
import sys
from collections import Counter
from types import SimpleNamespace as S

import bot
from forms import build_payload
from parsing import label, parse_sale

sys.stdout.reconfigure(encoding="utf-8")


def flat_text(t) -> str:
    if isinstance(t, str):
        return t
    return "".join(x if isinstance(x, str) else x.get("text", "") for x in t)


def in_topic(msg, by_id, topic_id) -> bool:
    """Сообщение в топике, если цепочка ответов ведёт к первому сообщению топика."""
    if topic_id is None:
        return True
    seen = set()
    while msg and msg["id"] not in seen:
        if msg["id"] == topic_id:
            return True
        seen.add(msg["id"])
        parent = msg.get("reply_to_message_id")
        if parent == topic_id:
            return True
        msg = by_id.get(parent)
    return False


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--forms", action="store_true")
    ap.add_argument("--since", default="")
    a = ap.parse_args()

    data = json.load(open(a.export, encoding="utf-8"))
    msgs = [m for m in data["messages"] if m.get("type") == "message"]
    by_id = {m["id"]: m for m in msgs}
    chat_id = bot.SALES_CHAT_ID or -100 - int(data.get("id", 0))
    link_base = f"https://t.me/c/{str(chat_id).removeprefix('-100')}"

    ok, problems, sellers = [], [], Counter()
    keys_seen = {r["key"] for r in bot.db.execute("SELECT key FROM sales")}
    for m in msgs:
        if a.since and m["date"][:10] < a.since:
            continue
        if not in_topic(m, by_id, bot.TICKETS_TOPIC_ID):
            continue
        text = flat_text(m.get("text", ""))
        rec = parse_sale(text)
        if not rec:
            continue
        link = f"{link_base}/{m['id']}"
        if bot.find_by_message(chat_id, m["id"]):
            continue  # уже есть в боте
        if rec["kind"] == "incomplete":
            problems.append((m, link, "нет Student ID / ИИН"))
            continue
        uid = int(str(m.get("from_id", "user0")).removeprefix("user").removeprefix("channel") or 0)
        row = bot.db.execute("SELECT name FROM sellers WHERE user_id=?", (uid,)).fetchone()
        seller = row["name"] if row else (m.get("from") or "неизвестно")
        _, _, missing = build_payload(rec, seller)
        if missing:
            problems.append((m, link, "не хватает: " + "; ".join(missing)))
            continue
        if rec["key"] in keys_seen:
            problems.append((m, link, "дубль: " + rec["key"]))
            continue
        keys_seen.add(rec["key"])
        ok.append((m, rec, text, uid, seller))
        sellers[seller] += 1

    print(f"Будет засчитано: {len(ok)}")
    for s, n in sellers.most_common():
        print(f"  {s}: {n}")
    if problems:
        print(f"\nНе засчитано ({len(problems)}) — исправьте сообщение в Telegram или внесите вручную:")
        for m, link, why in problems:
            first = flat_text(m.get("text", "")).splitlines()[0][:40]
            print(f"  {m['date'][:16]}  {m.get('from')}: «{first}» — {why}\n    {link}")

    if not a.apply:
        print("\nЭто была проверка. Чтобы засчитать: добавьте --apply (и --forms, чтобы отправить в формы)")
        return

    sent = failed = 0
    for m, rec, text, uid, seller in ok:
        fake = S(chat=S(id=chat_id), message_id=m["id"], from_user=S(id=uid, full_name=seller))
        row_id = bot.save(fake, rec, text)
        bot.db.execute("UPDATE sales SET created_at=?, form_sent=? WHERE id=?",
                       (m["date"], 0 if a.forms else 1, row_id))
        bot.db.commit()
        if a.forms:
            if await bot.send_to_form(row_id):
                sent += 1
            else:
                failed += 1
            await asyncio.sleep(1)  # не спамим Google
    print(f"\n✅ Засчитано: {len(ok)}" + (f", отправлено в формы: {sent}, ошибок: {failed}" if a.forms else
                                        " (в формы не отправлялось)"))
    if failed:
        print("Неотправленные можно дослать: python send_pending.py")


asyncio.run(main())
