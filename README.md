# Ticket bot

Telegram-бот для учёта продажи билетов на мероприятия студенческой организации. Продавцы присылают анкеты покупателей
в топик группы; бот засчитывает продажу продавцу, ищет дубли и сам отправляет анкету в нужную Google Форму.

*A Telegram bot that counts ticket sales for a student organisation: sellers post buyer forms in a group topic, the bot
credits the seller, catches duplicates and submits each form to the right Google Form.*

## Что умеет

- Разбирает анкету в свободном формате: ФИО, Student ID или ИИН, курс, школа или вуз, телефон, Telegram.
  Порядок строк не важен; понимает «8 7xx…», кириллические буквы в Student ID, невидимые символы из заметок.
- Студент КБТУ (есть Student ID) → форма для студентов, гость (есть ИИН) → форма для гостей.
- Отмечает анкету реакцией: 👍 — засчитано и отправлено, 🤔 — чего-то не хватает (бот пишет, чего именно).
  Исправленное сообщение бот перепроверяет сам.
- Не даёт продать второй билет тому же студенту.
- Если Google не ответил — досылает анкету позже.
- Команды: `/stats` (рейтинг продавцов), `/sales`, `/my`, `/who`, `/undo`, `/name`;
  для админов — `/del`, `/export` (CSV), `/reset`.
- `import_history.py` — засчитать старые анкеты из экспорта чата Telegram Desktop.

## Запуск

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
cp .env.example .env                           # и заполнить
.venv/bin/python bot.py
```

Настройки в `.env`: токен бота, ID админов, ID группы и топика (`/topicid` внутри топика), путь к базе SQLite
и ID двух Google Форм. `deploy/` — установка на сервер Ubuntu как служба systemd.

## Тесты

```bash
python test_parsing.py   # разбор анкет
python test_db.py        # анкета -> поля формы, повторная отправка, без реальных запросов в Google
```

## Данные

В репозитории нет токенов, ключей, ID реальных форм и базы с анкетами. Все имена, ID, ИИН и телефоны в тестах и
примерах вымышлены.

Автор: Omar Urazakov ([xlebur](https://github.com/xlebur)).
