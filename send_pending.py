"""Досылает в Google Формы анкеты, которые есть в базе, но ещё не отправлены. Запуск: python send_pending.py"""
import asyncio
import sys

import bot

sys.stdout.reconfigure(encoding="utf-8")


async def main():
    rows = bot.db.execute("SELECT id, name, seller FROM sales WHERE form_sent=0").fetchall()
    print(f"Не отправлено: {len(rows)}")
    for r in rows:
        ok = await bot.send_to_form(r["id"])
        print(f"  #{r['id']} {r['name']} (продавец: {r['seller']}) -> {'отправлено' if ok else 'ОШИБКА'}")


asyncio.run(main())
