"""Отчёт → JSON → проверенный план → личное подтверждение → Altegio."""
import asyncio
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.filters import CommandStart  # noqa: E402
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message  # noqa: E402

from altegio import Altegio  # noqa: E402
from executor import execute  # noqa: E402
from report_parser import parse_report  # noqa: E402
from rules import build_plan  # noqa: E402
from storage import Store  # noqa: E402

ALLOWED = {int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip()}
LOCAL_TZ = ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))
dp = Dispatcher()
alt = Altegio()
store = None
# Один процесс бота. Сериализуем отчёты одного пользователя/чата, чтобы поздний
# ответ ИИ по старому отчёту не восстановил устаревшее подтверждение.
locks = {}


def local_day():
    return datetime.now(LOCAL_TZ).date()


def allowed(user) -> bool:
    return user is not None and user.id in ALLOWED


async def reply_chunks(message, text: str):
    for offset in range(0, len(text), 3500):
        await message.answer(text[offset:offset + 3500])


@dp.message(CommandStart())
async def start(m: Message):
    if not allowed(m.from_user):
        return
    await m.answer("Пришлите отчёт по одному клиенту. Покажу план и попрошу подтверждение. Если нужно уточнение, пришлите полный исправленный отчёт.")


@dp.message(F.text)
async def on_report(m: Message):
    if not allowed(m.from_user):
        return
    async with locks.setdefault((m.from_user.id, m.chat.id), asyncio.Lock()):
        await handle_report(m)


async def handle_report(m: Message):
    store.invalidate(m.from_user.id, m.chat.id)
    today = local_day()
    try:
        parsed = await parse_report(m.text)
        plan = build_plan(parsed, today)
    except Exception as exc:
        logging.warning("Report parsing stopped: %s", type(exc).__name__)
        await m.answer("Не удалось получить корректный разбор. Ничего не выполнено. Проверьте отчёт и доступ к ИИ, затем пришлите полный отчёт ещё раз.")
        return
    if plan.questions:
        await reply_chunks(m, "Нужно уточнить, ничего не делаю:\n- " + "\n- ".join(plan.questions) + "\nПришлите полный исправленный отчёт.")
        return
    try:
        key = store.put(m.from_user.id, m.chat.id, m.text, plan, today)
    except ValueError as exc:
        await m.answer(str(exc))
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"ok:{key}"),
        InlineKeyboardButton(text="✖ Отмена", callback_data=f"no:{key}"),
    ]])
    lines = "\n".join(f"{i}. {s.text}" for i, s in enumerate(plan.steps, 1))
    preview = f"{plan.client}, {plan.visit_date:%d.%m.%Y} {plan.time}\n{lines}"
    if len(preview) > 3500:
        await reply_chunks(m, preview)
        preview = "Подтвердить план выше?"
    await m.answer(preview + "\nПодтверждение действует 30 минут, до смены местной даты.", reply_markup=kb)


@dp.callback_query(F.data.startswith(("ok:", "no:")))
async def on_button(c: CallbackQuery):
    if not allowed(c.from_user) or not isinstance(c.message, Message):
        await c.answer("Подтверждение недоступно.", show_alert=True)
        return
    action, key = c.data.split(":", 1)
    # Отвечаем сразу: разбор другого отчёта под блокировкой может занять дольше
    # срока жизни callback query в Telegram.
    await c.answer("Проверяю подтверждение…")
    async with locks.setdefault((c.from_user.id, c.message.chat.id), asyncio.Lock()):
        plan = store.claim(key, c.from_user.id, c.message.chat.id, action, local_day())
        if plan is None:
            await c.message.answer("План устарел, уже обработан или принадлежит другому пользователю.")
            return
        await c.message.edit_reply_markup(reply_markup=None)
        if action == "no":
            await c.message.answer("Отменено.")
            return
        await c.message.answer("Выполняю подтверждённый план…")
        result = await execute(plan, alt, store)
        await reply_chunks(c.message, f"{plan.client}, {plan.time}\n{result}")


async def main():
    global store
    if not ALLOWED:
        raise RuntimeError("Заполните ALLOWED_USER_IDS: без списка разрешённых пользователей бот не запускается.")
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise RuntimeError("Добавьте OPENAI_API_KEY в локальный .env.")
    logging.basicConfig(level=logging.INFO)
    # Не логируем отчёты, телефон клиента и сырые ответы внешних API.
    store = Store(os.getenv("BOT_DB_PATH", "data/bot.sqlite3"))
    try:
        async with Bot(os.environ["TELEGRAM_BOT_TOKEN"]) as bot:
            await dp.start_polling(bot)
    finally:
        store.close()


if __name__ == "__main__":
    asyncio.run(main())
