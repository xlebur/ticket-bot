"""Телеграм-бот: считает, кто сколько продал билетов, по анкетам студентов в топике «tickets»
и отправляет каждую анкету в Google Форму: КБТУ (есть студ. ID) / гости из вне (есть ИИН)."""
import asyncio
import csv
import io
import logging
import os
import sqlite3
from datetime import datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BotCommand, BufferedInputFile, Message, ReactionTypeEmoji
from dotenv import load_dotenv

from forms import SCHOOLS, build_payload, match_school, submit
from parsing import label, parse_sale

load_dotenv()
env = os.getenv
TOKEN = env("BOT_TOKEN")
ADMIN_IDS = {int(x) for x in env("ADMIN_IDS", "").replace(" ", "").split(",") if x}
DB_PATH = env("DB_PATH", "tickets.db")
SALES_CHAT_ID = int(env("SALES_CHAT_ID")) if env("SALES_CHAT_ID") else None
TICKETS_TOPIC_ID = int(env("TICKETS_TOPIC_ID")) if env("TICKETS_TOPIC_ID") else None
RETRY_EVERY = 60  # сек: повтор отправки в форму, если Google не ответил

log = logging.getLogger("ticket_bot")
router = Router()

# ---------- база ----------
FIELDS = ["kind", "name", "student_id", "iin", "course", "place", "phone", "tg", "key"]
db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
# встроенный lower() в SQLite не понимает кириллицу — берём питоновский
db.create_function("ulower", 1, lambda s: (s or "").lower().replace("ё", "е"), deterministic=True)
db.execute(
    """CREATE TABLE IF NOT EXISTS sales(
        id INTEGER PRIMARY KEY,
        chat_id INTEGER, message_id INTEGER,
        user_id INTEGER, seller TEXT, created_at TEXT, raw TEXT,
        kind TEXT, name TEXT, student_id TEXT, iin TEXT, course TEXT,
        place TEXT, phone TEXT, tg TEXT, qty INTEGER DEFAULT 1, key TEXT,
        UNIQUE(chat_id, message_id))"""
)
for col in ("form_sent INTEGER DEFAULT 0", "seller_username TEXT DEFAULT ''"):
    try:
        db.execute(f"ALTER TABLE sales ADD COLUMN {col}")
    except sqlite3.OperationalError:
        pass  # колонка уже есть
db.execute("CREATE TABLE IF NOT EXISTS sellers(user_id INTEGER PRIMARY KEY, name TEXT)")
db.commit()

# Меню команд, которое Telegram показывает при вводе «/»
COMMANDS = [
    ("stats", "Рейтинг продавцов"),
    ("sales", "Кто какие билеты продал (/sales имя — один продавец)"),
    ("who", "Кто продал билет студенту: /who фамилия | ID | ИИН"),
    ("my", "Мои продажи"),
    ("name", "Моё имя в «кто продал билет?»: /name Имя Фамилия"),
    ("undo", "Отменить продажу (ответом на анкету)"),
    ("del", "Удалить продажу: /del ссылка | ID | ИИН (админ)"),
    ("export", "Выгрузить все продажи в CSV (админ)"),
    ("help", "Помощь и формат анкеты"),
    ("topicid", "Показать id чата и топика"),
]


# ---------- helpers ----------
def seller_name(user) -> str:
    """Имя для поля «кто продал билет?»: заданное через /name или имя в Telegram."""
    row = db.execute("SELECT name FROM sellers WHERE user_id=?", (user.id,)).fetchone()
    return row["name"] if row else user.full_name


async def is_admin(m: Message) -> bool:
    if m.from_user.id in ADMIN_IDS:
        return True
    if m.chat.type in ("group", "supergroup"):
        member = await m.bot.get_chat_member(m.chat.id, m.from_user.id)
        return member.status in ("administrator", "creator")
    return False


async def react(m: Message, emoji: str):
    try:
        await m.react([ReactionTypeEmoji(emoji=emoji)])
    except Exception:
        pass


def is_sales_message(m: Message) -> bool:
    """Анкеты принимаются только из нужной группы и только из топика tickets."""
    if m.from_user is None or m.from_user.is_bot:
        return False
    if SALES_CHAT_ID is not None and m.chat.id != SALES_CHAT_ID:
        return False
    if TICKETS_TOPIC_ID is not None and not (m.is_topic_message and m.message_thread_id == TICKETS_TOPIC_ID):
        return False
    return True


def find_by_message(chat_id: int, message_id: int):
    return db.execute("SELECT * FROM sales WHERE chat_id=? AND message_id=?", (chat_id, message_id)).fetchone()


def kind_title(kind: str) -> str:
    return "КБТУ" if kind == "ours" else "гость"


# ---------- команды ----------
@router.message(Command("start", "help"))
async def cmd_help(m: Message):
    await m.answer(
        "🎟 <b>Бот учёта продажи билетов</b>\n\n"
        "Скидывайте анкеты в топик <b>tickets</b>: одно сообщение = один студент = один билет. "
        "Бот засчитает продажу вам и сам заполнит Google Форму.\n\n"
        "<b>Студент КБТУ</b> (есть Student ID):\n<code>Асан Тестов\n26B000113\n1 курс\nШХИ\n+77000000630\n@asan_test</code>\n\n"
        "<b>Гость из вне</b> (есть ИИН):\n<code>Иванов Иван\n000101500069\n2 курс\nМуит\n+77000000825\nguest_test</code>\n\n"
        "Школы КБТУ: " + ", ".join(SCHOOLS) + "\n\n"
        "👍 — засчитано и отправлено в форму\n🤔 — чего-то не хватает, бот напишет чего. "
        "Исправьте сообщение — бот отправит сам.\n\n"
        "<b>Команды</b>\n"
        + "\n".join(f"/{c} — {d}" for c, d in COMMANDS)
        + "\n/reset yes — обнулить счётчик (админ)",
        parse_mode="HTML",
    )


@router.message(Command("topicid"))
async def cmd_topicid(m: Message):
    await m.reply(
        f"SALES_CHAT_ID={m.chat.id}\n"
        f"TICKETS_TOPIC_ID={m.message_thread_id if m.is_topic_message else '(это не топик)'}"
    )


@router.message(Command("name"))
async def cmd_name(m: Message, command: CommandObject):
    name = (command.args or "").strip()
    if not name:
        return await m.reply(f"Сейчас в формах вы: <b>{seller_name(m.from_user)}</b>\n"
                             f"Изменить: /name Имя Фамилия", parse_mode="HTML")
    db.execute("INSERT OR REPLACE INTO sellers(user_id, name) VALUES(?,?)", (m.from_user.id, name[:100]))
    db.execute("UPDATE sales SET seller=? WHERE user_id=?", (name[:100], m.from_user.id))
    db.commit()
    await m.reply(f"✅ Теперь в «кто продал билет?» будет: {name}\n"
                  f"(в уже отправленных формах имя не поменяется)")


@router.message(Command("stats"))
async def cmd_stats(m: Message):
    rows = db.execute(
        "SELECT seller, COUNT(*) t, SUM(kind='ours') o FROM sales GROUP BY user_id ORDER BY t DESC"
    ).fetchall()
    if not rows:
        return await m.answer("Пока никто ничего не продал.")
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"{medals[i] if i < 3 else f'{i + 1}.'} {r['seller']} — <b>{r['t']}</b> "
        f"(КБТУ {r['o']}, гости {r['t'] - r['o']})"
        for i, r in enumerate(rows)
    ]
    total, ours = sum(r["t"] for r in rows), sum(r["o"] for r in rows)
    pending = db.execute("SELECT COUNT(*) FROM sales WHERE form_sent=0").fetchone()[0]
    await m.answer(
        "📊 <b>Продажи билетов</b>\n\n" + "\n".join(lines)
        + f"\n\nВсего: <b>{total}</b> (КБТУ {ours}, гости {total - ours})"
        + (f"\n⏳ Ждут отправки в форму: {pending}" if pending else ""),
        parse_mode="HTML",
    )


@router.message(Command("my"))
async def cmd_my(m: Message):
    rows = db.execute("SELECT * FROM sales WHERE user_id=? ORDER BY id", (m.from_user.id,)).fetchall()
    if not rows:
        return await m.answer("У вас пока нет продаж.")
    lines = [f"{i}. {label(r)} — {kind_title(r['kind'])}" + ("" if r["form_sent"] else " ⏳")
             for i, r in enumerate(rows, 1)]
    await m.answer(f"🎟 Ваши продажи: {len(rows)}\n" + "\n".join(lines[-100:]))


@router.message(Command("undo"))
async def cmd_undo(m: Message):
    if not m.reply_to_message:
        return await m.answer("Ответьте командой /undo на сообщение с анкетой.")
    r = find_by_message(m.chat.id, m.reply_to_message.message_id)
    if not r:
        return await m.answer("Это сообщение не засчитано как продажа.")
    if r["user_id"] != m.from_user.id and not await is_admin(m):
        return await m.answer("Отменить можно только свою продажу.")
    db.execute("DELETE FROM sales WHERE id=?", (r["id"],))
    db.commit()
    await react(m.reply_to_message, "👎")
    note = ("\n❗ Анкета уже ушла в Google Форму — удалите эту строку в таблице ответов вручную."
            if r["form_sent"] else "")
    await m.answer(f"↩️ Отменено: {label(r)}{note}")


async def send_long(m: Message, text: str, limit: int = 3800):
    """Telegram режет сообщения длиннее 4096 символов — шлём по частям."""
    chunk = ""
    for line in text.split("\n"):
        if len(chunk) + len(line) + 1 > limit:
            await m.answer(chunk, parse_mode="HTML")
            chunk = ""
        chunk += line + "\n"
    if chunk.strip():
        await m.answer(chunk, parse_mode="HTML")


def html(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def ticket_line(i: int, r) -> str:
    ident = r["student_id"] if r["kind"] == "ours" else f"ИИН {r['iin']}"
    where = r["place"] or ("КБТУ" if r["kind"] == "ours" else "гость")
    return f"{i}. {html(r['name'] or '—')} · {ident} · {html(where)} · {r['created_at'][5:16].replace('T', ' ')}"


@router.message(Command("sales"))
async def cmd_sales(m: Message, command: CommandObject):
    """Кто какие билеты продал: все продавцы или один (по имени / @нику)."""
    q = (command.args or "").strip()
    if q:
        ql = q.lower().replace("ё", "е")
        rows = db.execute(
            "SELECT * FROM sales WHERE ulower(seller) LIKE ? OR ulower(seller_username)=? ORDER BY seller, id",
            (f"%{ql}%", ql.lstrip("@"))).fetchall()
        if not rows:
            return await m.answer(f"Не нашёл продавца «{q}». Список продавцов: /stats")
    else:
        rows = db.execute("SELECT * FROM sales ORDER BY seller, id").fetchall()
        if not rows:
            return await m.answer("Пока никто ничего не продал.")
    groups: dict[int, list] = {}
    for r in rows:
        groups.setdefault(r["user_id"], []).append(r)
    parts = []
    for items in sorted(groups.values(), key=len, reverse=True):
        ours = sum(r["kind"] == "ours" for r in items)
        uname = next((r["seller_username"] for r in items if r["seller_username"]), "")
        head = f"<b>{html(items[0]['seller'])}</b>" + (f" @{uname}" if uname else "")
        parts.append(f"{head} — {len(items)} бил. (КБТУ {ours}, гости {len(items) - ours})")
        parts += [ticket_line(i, r) for i, r in enumerate(items, 1)]
        parts.append("")
    await send_long(m, "🎟 <b>Кто какие билеты продал</b>\n\n" + "\n".join(parts))


@router.message(Command("who"))
async def cmd_who(m: Message, command: CommandObject):
    """Кто продал билет конкретному студенту."""
    q = (command.args or "").strip()
    if not q:
        return await m.answer("Кто продал билет: /who фамилия | Student ID | ИИН\nНапример: /who Ким")
    rows = db.execute(
        "SELECT * FROM sales WHERE upper(student_id)=? OR iin=? OR ulower(name) LIKE ? ORDER BY id LIMIT 30",
        (q.upper(), q, f"%{q.lower().replace('ё', 'е')}%")).fetchall()
    if not rows:
        return await m.answer(f"Не нашёл студента «{q}».")
    lines = [ticket_line(i, r) + f"\n   продал: <b>{html(r['seller'])}</b>" for i, r in enumerate(rows, 1)]
    await send_long(m, "🔎 <b>Результаты</b>\n\n" + "\n".join(lines))


def find_for_delete(arg: str):
    """Ищет продажу по ссылке на сообщение, номеру сообщения, Student ID или ИИН."""
    arg = arg.strip().rstrip("/")
    if "t.me/" in arg:
        arg = arg.split("?")[0].split("/")[-1]
    if arg.isdigit() and len(arg) == 12:  # ИИН
        return db.execute("SELECT * FROM sales WHERE iin=?", (arg,)).fetchone()
    if arg.isdigit():  # номер сообщения
        return db.execute("SELECT * FROM sales WHERE message_id=?", (int(arg),)).fetchone()
    return db.execute("SELECT * FROM sales WHERE upper(student_id)=?", (arg.upper(),)).fetchone()


@router.message(Command("del"))
async def cmd_del(m: Message, command: CommandObject):
    if not await is_admin(m):
        return await m.answer("Только для админов.")
    if not command.args:
        return await m.answer("Удалить продажу: /del ссылка_на_сообщение | Student ID | ИИН\n"
                              "Например: /del 26B000113")
    r = find_for_delete(command.args)
    if not r:
        return await m.answer("Не нашёл такую продажу в базе.")
    db.execute("DELETE FROM sales WHERE id=?", (r["id"],))
    db.commit()
    note = ("\n❗ Анкета уже в Google Форме — удалите эту строку в таблице ответов вручную."
            if r["form_sent"] else "")
    await m.answer(f"🗑 Удалено: {label(r)} ({kind_title(r['kind'])}, продавец: {r['seller']}){note}")


@router.message(Command("export"))
async def cmd_export(m: Message):
    if not await is_admin(m):
        return await m.answer("Только для админов.")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Тип", "ФИО", "Student ID", "ИИН", "Курс", "Школа/Вуз", "Телефон", "Telegram",
                "Продавец", "Дата", "В форме"])
    for r in db.execute("SELECT * FROM sales ORDER BY kind DESC, id"):
        w.writerow([kind_title(r["kind"]), r["name"], r["student_id"],
                    r["iin"] and f'="{r["iin"]}"',  # чтобы Excel не съел ведущий ноль
                    r["course"], r["place"], r["phone"], r["tg"], r["seller"], r["created_at"],
                    "да" if r["form_sent"] else "нет"])
    data = buf.getvalue().encode("utf-8-sig")
    await m.answer_document(BufferedInputFile(data, filename=f"sales_{datetime.now():%Y-%m-%d_%H-%M}.csv"))


@router.message(Command("reset"))
async def cmd_reset(m: Message, command: CommandObject):
    if not await is_admin(m):
        return await m.answer("Только для админов.")
    if (command.args or "").strip().lower() != "yes":
        return await m.answer("Это обнулит счётчик продаж в боте (ответы в Google Формах останутся). "
                              "Подтвердите: /reset yes")
    db.execute("DELETE FROM sales")
    db.commit()
    await m.answer("🗑 Счётчик продаж обнулён.")


# ---------- приём анкет ----------
def save(m: Message, rec: dict, text: str, row_id: int | None = None) -> int:
    if rec["kind"] == "ours":  # в базе храним школу так, как она записана в форме
        rec = {**rec, "place": match_school(rec["place"]) or rec["place"]}
    vals = [rec[f] for f in FIELDS]
    if row_id:
        db.execute(f"UPDATE sales SET raw=?, {', '.join(f + '=?' for f in FIELDS)} WHERE id=?",
                   (text, *vals, row_id))
    else:
        cur = db.execute(
            f"INSERT INTO sales(chat_id,message_id,user_id,seller,seller_username,created_at,raw,{','.join(FIELDS)})"
            f" VALUES({','.join('?' * (7 + len(FIELDS)))})",
            (m.chat.id, m.message_id, m.from_user.id, seller_name(m.from_user),
             getattr(m.from_user, "username", None) or "",
             datetime.now().isoformat(timespec="seconds"), text, *vals),
        )
        row_id = cur.lastrowid
    db.commit()
    return row_id


async def send_to_form(row_id: int) -> bool:
    r = db.execute("SELECT * FROM sales WHERE id=?", (row_id,)).fetchone()
    if not r or r["form_sent"]:
        return True
    form, fields, missing = build_payload(r, r["seller"])
    if missing:
        return False
    try:
        await submit(form, fields)
    except Exception:
        log.exception("Не удалось отправить анкету %s в форму", row_id)
        return False
    db.execute("UPDATE sales SET form_sent=1 WHERE id=?", (row_id,))
    db.commit()
    return True


async def retry_loop():
    """Досылает в формы анкеты, которые не ушли из-за сбоя сети/Google."""
    while True:
        await asyncio.sleep(RETRY_EVERY)
        for (row_id,) in db.execute("SELECT id FROM sales WHERE form_sent=0").fetchall():
            await send_to_form(row_id)


def in_tickets_topic(m: Message) -> bool:
    return ((SALES_CHAT_ID is None or m.chat.id == SALES_CHAT_ID) and
            (TICKETS_TOPIC_ID is None or (m.is_topic_message and m.message_thread_id == TICKETS_TOPIC_ID)))


async def handle(m: Message, edited: bool):
    # Анонимный админ / сообщение от имени канала: Telegram не говорит боту, кто это написал
    if m.sender_chat and in_tickets_topic(m) and not edited:
        rec = parse_sale(m.text or m.caption)
        if rec:
            await react(m, "🤔")
            await m.reply("🤔 Не засчитано: сообщение отправлено анонимно (от имени группы/канала), "
                          "бот не знает, кто продавец.\nВыключите «Анонимность» в правах админа "
                          "или отправьте от своего имени.")
        return
    if not is_sales_message(m):
        # Анкета пришла не туда — пишем в лог, а в личке подсказываем, куда её отправить
        if m.from_user and not m.from_user.is_bot:
            rec = parse_sale(m.text or m.caption)
            if rec:
                log.info("Анкета вне топика tickets: chat=%s thread=%s msg=%s from=%s",
                         m.chat.id, m.message_thread_id, m.message_id, m.from_user.id)
                if m.chat.type == "private" and not edited:
                    await m.reply("Анкеты засчитываются только в топике <b>tickets</b> группы. "
                                  "Отправьте её туда — бот поставит 👍.", parse_mode="HTML")
        return
    text = m.text or m.caption
    rec = parse_sale(text)
    existing = find_by_message(m.chat.id, m.message_id)

    if existing and existing["form_sent"]:
        if edited:
            await m.reply("ℹ️ Эта анкета уже отправлена в Google Форму — бот не может её там изменить. "
                          "Исправьте строку в таблице ответов вручную.")
        return
    if not rec:
        if existing:  # после правки перестало быть анкетой
            db.execute("DELETE FROM sales WHERE id=?", (existing["id"],))
            db.commit()
        elif not edited and len([ln for ln in (text or "").splitlines() if ln.strip()]) >= 4:
            # похоже на анкету, но разобрать не получилось — не молчим
            log.info("Не распознана анкета msg=%s text=%r", m.message_id, (text or "")[:300])
            await react(m, "🤔")
            await m.reply("🤔 Не понял анкету. Нужны строки: ФИО, Student ID (КБТУ) или ИИН (гость), "
                          "курс, школа/вуз, телефон, тг ник. Формат: /help")
        return
    if rec["kind"] == "incomplete":
        await react(m, "🤔")
        return await m.reply("🤔 Не засчитано: нет Student ID (для КБТУ) или ИИН (для гостей). "
                             "Исправьте сообщение — бот засчитает автоматически.")

    _, _, missing = build_payload(rec, seller_name(m.from_user))
    if missing:
        await react(m, "🤔")
        return await m.reply(f"🤔 Не засчитано ({kind_title(rec['kind'])}): не хватает — "
                             + "; ".join(missing) + ".\nИсправьте сообщение — бот засчитает автоматически.")

    dup = db.execute("SELECT seller FROM sales WHERE key=? AND NOT (chat_id=? AND message_id=?)",
                     (rec["key"], m.chat.id, m.message_id)).fetchone()
    if dup:
        what = "Student ID " + rec["student_id"] if rec["kind"] == "ours" else "ИИН " + rec["iin"]
        await react(m, "🤔")
        return await m.reply(f"⚠️ Не засчитано: студент с {what} уже записан (продавец: {dup['seller']}).")

    row_id = save(m, rec, text, existing["id"] if existing else None)
    if await send_to_form(row_id):
        await react(m, "👍")
    else:
        await react(m, "✍️")
        await m.reply("⏳ Засчитано, но Google Форма сейчас не ответила — бот дошлёт сам.")


@router.message(F.text | F.caption)
async def on_message(m: Message):
    await handle(m, edited=False)


@router.edited_message(F.text | F.caption)
async def on_edit(m: Message):
    await handle(m, edited=True)


async def main():
    if not TOKEN:
        raise SystemExit("Укажите BOT_TOKEN в файле .env")
    logging.basicConfig(level=logging.INFO)
    if TICKETS_TOPIC_ID is None:
        log.warning("TICKETS_TOPIC_ID не задан — засчитываются сообщения из всех топиков")
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)

    async def log_incoming(handler, event: Message, data):
        """Пишем в лог каждое сообщение из группы — для разбора, почему что-то не засчиталось."""
        try:
            u, sc = event.from_user, event.sender_chat
            log.info("IN msg=%s chat=%s thread=%s topic=%s from=%s bot=%s sender_chat=%s fwd=%s type=%s text=%r",
                     event.message_id, event.chat.id, event.message_thread_id, event.is_topic_message,
                     u.id if u else None, u.is_bot if u else None, sc.id if sc else None,
                     bool(event.forward_origin), event.content_type, (event.text or event.caption or "")[:60])
        except Exception:
            log.exception("log_incoming")
        return await handler(event, data)

    dp.message.outer_middleware(log_incoming)
    dp.edited_message.outer_middleware(log_incoming)
    try:
        await bot.set_my_commands([BotCommand(command=c, description=d[:256]) for c, d in COMMANDS])
    except Exception:
        log.exception("Не удалось установить меню команд")
    asyncio.create_task(retry_loop())
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
