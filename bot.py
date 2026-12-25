import asyncio
import os
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DB_PATH = os.getenv("DB_PATH", "bot.sqlite3")

if not TOKEN:
    raise RuntimeError("Set BOT_TOKEN environment variable.")
if not ADMIN_ID:
    raise RuntimeError("Set ADMIN_ID environment variable to your numeric Telegram user ID.")

bot = Bot(TOKEN)
dp = Dispatcher()

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            joined_at TEXT NOT NULL,
            helped INTEGER NOT NULL DEFAULT 0,
            queue_no INTEGER
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS clicks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            clicked_at TEXT NOT NULL
        )""")

def setting(key, default=""):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

def set_setting(key, value):
    with db() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

def is_admin(user_id):
    return user_id == ADMIN_ID

def main_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="🔗 Перейти по ссылке участника", callback_data="open_link")
    b.button(text="✅ Я помог", callback_data="confirm_help")
    b.button(text="📍 Мой номер в очереди", callback_data="my_queue")
    b.adjust(1)
    return b.as_markup()

def admin_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="📊 Статистика", callback_data="admin_stats")
    b.button(text="👥 Очередь", callback_data="admin_queue")
    b.button(text="ℹ️ Как назначить ссылку", callback_data="admin_help")
    b.adjust(1)
    return b.as_markup()

@dp.message(CommandStart())
async def start(message: Message):
    u = message.from_user
    with db() as c:
        c.execute("""INSERT OR IGNORE INTO users(user_id,username,first_name,joined_at)
                     VALUES(?,?,?,?)""",
                  (u.id, u.username or "", u.first_name or "",
                   datetime.now(timezone.utc).isoformat()))
    await message.answer(
        "🍏 Добро пожаловать в «iPhone Помощь»!\n\n"
        "Чтобы зарегистрироваться в очереди:\n"
        "1. Нажми «Перейти по ссылке участника».\n"
        "2. После перехода вернись сюда и нажми «Я помог».\n\n"
        "Важно: бот фиксирует нажатия кнопок, но не может самостоятельно "
        "проверить действия на стороннем сайте или в другом приложении.",
        reply_markup=main_keyboard()
    )

@dp.callback_query(F.data == "open_link")
async def open_link(call: CallbackQuery):
    url = setting("active_url")
    label = setting("active_label", "участнику")
    if not url:
        await call.answer("Администратор пока не назначил ссылку.", show_alert=True)
        return
    with db() as c:
        c.execute("INSERT INTO clicks(user_id,clicked_at) VALUES(?,?)",
                  (call.from_user.id, datetime.now(timezone.utc).isoformat()))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Открыть ссылку: {label}", url=url)]
    ])
    await call.message.answer(
        "Вот ссылка назначенного участника. После перехода вернись в бот "
        "и нажми «Я помог».", reply_markup=kb
    )
    await call.answer()

@dp.callback_query(F.data == "confirm_help")
async def confirm_help(call: CallbackQuery):
    with db() as c:
        row = c.execute("SELECT helped, queue_no FROM users WHERE user_id=?",
                        (call.from_user.id,)).fetchone()
        if row and row["helped"]:
            await call.answer(f"Ты уже зарегистрирован(а). Номер: {row['queue_no']}.",
                              show_alert=True)
            return
        click = c.execute("SELECT COUNT(*) AS n FROM clicks WHERE user_id=?",
                          (call.from_user.id,)).fetchone()["n"]
        if not click:
            await call.answer("Сначала нажми «Перейти по ссылке участника».",
                              show_alert=True)
            return
        next_no = c.execute("SELECT COALESCE(MAX(queue_no),0)+1 AS n FROM users "
                            "WHERE queue_no IS NOT NULL").fetchone()["n"]
        c.execute("UPDATE users SET helped=1, queue_no=? WHERE user_id=?",
                  (next_no, call.from_user.id))
    await call.message.answer(
        f"🎉 Готово! Твоё подтверждение принято.\n"
        f"Твой номер в очереди: №{next_no}\n\n"
        "Помни: нажатие подтверждает твоё заявление, а не проверяет выполнение "
        "действия на внешнем ресурсе."
    )
    await call.answer("Ты добавлен(а) в очередь!")

@dp.callback_query(F.data == "my_queue")
async def my_queue(call: CallbackQuery):
    with db() as c:
        row = c.execute("SELECT helped,queue_no FROM users WHERE user_id=?",
                        (call.from_user.id,)).fetchone()
    if row and row["helped"]:
        await call.answer(f"Твой номер: №{row['queue_no']}", show_alert=True)
    else:
        await call.answer("Ты ещё не зарегистрирован(а) в очереди.", show_alert=True)

@dp.message(Command("admin"))
async def admin(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "🛠 Панель администратора\n\n"
        "Команды:\n"
        "/setlink НАЗВАНИЕ https://example.com — назначить ссылку\n"
        "/clearlink — убрать текущую ссылку\n"
        "/stats — статистика\n"
        "/queue — последние участники очереди\n"
        "/export — выгрузить очередь в CSV",
        reply_markup=admin_keyboard()
    )

@dp.message(Command("setlink"))
async def setlink(message: Message):
    if not is_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) != 3:
        await message.answer("Формат: /setlink Имя https://example.com")
        return
    label, url = parts[1], parts[2].strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        await message.answer("Нужна корректная ссылка, начинающаяся с https:// или http://")
        return
    set_setting("active_label", label[:50])
    set_setting("active_url", url)
    await message.answer(f"✅ Активная ссылка назначена: {label}\n{url}")

@dp.message(Command("clearlink"))
async def clearlink(message: Message):
    if not is_admin(message.from_user.id):
        return
    set_setting("active_url", "")
    set_setting("active_label", "")
    await message.answer("Текущая ссылка удалена.")

@dp.message(Command("stats"))
async def stats(message: Message):
    if not is_admin(message.from_user.id):
        return
    with db() as c:
        users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        queued = c.execute("SELECT COUNT(*) n FROM users WHERE queue_no IS NOT NULL").fetchone()["n"]
        clicks = c.execute("SELECT COUNT(*) n FROM clicks").fetchone()["n"]
    await message.answer(f"📊 Статистика\nПользователей: {users}\n"
                         f"Нажатий на кнопку перехода: {clicks}\nВ очереди: {queued}")

@dp.message(Command("queue"))
async def queue(message: Message):
    if not is_admin(message.from_user.id):
        return
    with db() as c:
        rows = c.execute("SELECT queue_no,first_name,username,user_id FROM users "
                         "WHERE queue_no IS NOT NULL ORDER BY queue_no DESC LIMIT 20").fetchall()
    if not rows:
        await message.answer("Очередь пока пуста.")
        return
    lines = ["👥 Последние участники очереди:"]
    for r in reversed(rows):
        who = ("@" + r["username"]) if r["username"] else (r["first_name"] or str(r["user_id"]))
        lines.append(f"№{r['queue_no']} — {who}")
    await message.answer("\n".join(lines))

@dp.message(Command("export"))
async def export(message: Message):
    if not is_admin(message.from_user.id):
        return
    import csv
    from io import StringIO
    with db() as c:
        rows = c.execute("SELECT queue_no,user_id,username,first_name,joined_at "
                         "FROM users WHERE queue_no IS NOT NULL ORDER BY queue_no").fetchall()
    out = StringIO()
    w = csv.writer(out)
    w.writerow(["queue_no","telegram_user_id","username","first_name","joined_at"])
    for r in rows:
        w.writerow(list(r))
    from aiogram.types import BufferedInputFile
    await message.answer_document(BufferedInputFile(out.getvalue().encode("utf-8-sig"),
                                                     filename="queue.csv"))

@dp.callback_query(F.data.startswith("admin_"))
async def admin_buttons(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа.", show_alert=True)
        return
    if call.data == "admin_stats":
        with db() as c:
            users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            queued = c.execute("SELECT COUNT(*) n FROM users WHERE queue_no IS NOT NULL").fetchone()["n"]
            clicks = c.execute("SELECT COUNT(*) n FROM clicks").fetchone()["n"]
        await call.message.answer(f"Пользователей: {users}\nНажатий: {clicks}\nВ очереди: {queued}")
    elif call.data == "admin_queue":
        await queue(call.message)
    else:
        await call.message.answer(
            "Назначить ссылку: /setlink Имя https://example.com\n"
            "Убрать ссылку: /clearlink\n"
            "Очередь: /queue\nСтатистика: /stats"
        )
    await call.answer()

async def main():
    init_db()
    print("Bot started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
