"""Отчёт → JSON → проверенный план → личное подтверждение → Altegio."""
import asyncio
import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.filters import Command, CommandStart  # noqa: E402
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup  # noqa: E402

from altegio import Altegio  # noqa: E402
from executor import execute  # noqa: E402
from report_parser import parse_report  # noqa: E402
from rules import build_plan  # noqa: E402
from storage import Store  # noqa: E402
from locations import LOCATIONS, LOCATION_IDS, PAGE_COUNT, PAGE_SIZE, short_title  # noqa: E402

ALLOWED = {int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip()}
LOCAL_TZ = ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))
dp = Dispatcher()
store = None
# Один процесс бота. Сериализуем отчёты одного пользователя/чата, чтобы поздний
# ответ ИИ по старому отчёту не восстановил устаревшее подтверждение.
locks = {}
CHOOSE_LOCATION = "🏥 Выбрать филиал"
MAIN_MENU = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=CHOOSE_LOCATION)]], resize_keyboard=True)


def locations_keyboard(owner: int, chat: int, page: int = 0):
    if page < 0 or page >= PAGE_COUNT:
        raise ValueError("Нет такой страницы филиалов.")
    rows = [[InlineKeyboardButton(text=short_title(location), callback_data=f"branch:{owner}:{chat}:{location}")]
            for location in LOCATION_IDS[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
    navigation = []
    if page:
        navigation.append(InlineKeyboardButton(text="⬅ Назад", callback_data=f"branches:{owner}:{chat}:{page - 1}"))
    if page + 1 < PAGE_COUNT:
        navigation.append(InlineKeyboardButton(text="Далее ➡", callback_data=f"branches:{owner}:{chat}:{page + 1}"))
    if navigation:
        rows.append(navigation)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def locations_prompt(owner: int, chat: int, page: int = 0):
    selected = store.get_location(owner, chat)
    prefix = f"Сейчас выбран: {short_title(selected)}.\n" if selected in LOCATIONS else ""
    return prefix + f"Выберите филиал для отчётов. Страница {page + 1} из {PAGE_COUNT}."


async def show_locations(message: Message):
    await message.answer(locations_prompt(message.from_user.id, message.chat.id),
                         reply_markup=locations_keyboard(message.from_user.id, message.chat.id))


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
    await m.answer("Выберите филиал, затем пришлите отчёт по одному клиенту. Покажу план и попрошу подтверждение. Для смены филиала используйте кнопку внизу.", reply_markup=MAIN_MENU)
    await show_locations(m)


@dp.message(Command("branches", "filials"))
@dp.message(F.text == CHOOSE_LOCATION)
async def choose_location(m: Message):
    if allowed(m.from_user):
        await show_locations(m)


@dp.callback_query(F.data.startswith(("branch:", "branches:")))
async def on_location(c: CallbackQuery):
    if not allowed(c.from_user) or not isinstance(c.message, Message):
        await c.answer("Выбор недоступен.", show_alert=True)
        return
    try:
        action, owner, chat, value = c.data.split(":")
        owner, chat, value = int(owner), int(chat), int(value)
        if owner != c.from_user.id or chat != c.message.chat.id:
            raise ValueError
        if action == "branch" and value not in LOCATIONS:
            raise ValueError
        if action == "branches" and not 0 <= value < PAGE_COUNT:
            raise ValueError
    except (ValueError, TypeError):
        await c.answer("Это меню недоступно. Откройте свой список филиалов.", show_alert=True)
        return
    await c.answer()
    async with locks.setdefault((owner, chat), asyncio.Lock()):
        if action == "branches":
            await c.message.edit_text(locations_prompt(owner, chat, value), reply_markup=locations_keyboard(owner, chat, value))
            return
        store.set_location(owner, chat, value)
        await c.message.edit_text(f"Выбран филиал: {short_title(value)}.")
        await c.message.answer("Теперь пришлите отчёт по одному клиенту. Для смены филиала используйте кнопку внизу.", reply_markup=MAIN_MENU)


@dp.message(F.text)
async def on_report(m: Message):
    if not allowed(m.from_user):
        return
    async with locks.setdefault((m.from_user.id, m.chat.id), asyncio.Lock()):
        await handle_report(m)


async def handle_report(m: Message):
    store.invalidate(m.from_user.id, m.chat.id)
    location_id = store.get_location(m.from_user.id, m.chat.id)
    if location_id not in LOCATIONS:
        await m.answer("Сначала выберите филиал. После выбора пришлите отчёт ещё раз.", reply_markup=MAIN_MENU)
        await show_locations(m)
        return
    today = local_day()
    try:
        parsed = await parse_report(m.text)
        plan = build_plan(parsed, today, location_id=location_id)
    except Exception as exc:
        logging.warning("Report parsing stopped: %s", type(exc).__name__)
        await m.answer("Не удалось получить корректный разбор. Ничего не выполнено. Проверьте отчёт и доступ к ИИ, затем пришлите полный отчёт ещё раз.")
        return
    if plan.questions:
        await reply_chunks(m, f"Филиал: {short_title(location_id)}\nНужно уточнить, ничего не делаю:\n- " + "\n- ".join(plan.questions) + "\nПришлите полный исправленный отчёт.")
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
    preview = f"Филиал: {short_title(location_id)}\n{plan.client}, {plan.visit_date:%d.%m.%Y} {plan.time}\n{lines}"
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
        selected = store.get_location(c.from_user.id, c.message.chat.id)
        if plan.location_id not in LOCATIONS or plan.location_id != selected:
            await c.message.answer("Филиал изменился или старый план не привязан к филиалу. Пришлите отчёт заново. Ничего не выполнено.")
            return
        await c.message.answer("Выполняю подтверждённый план…")
        result = await execute(plan, Altegio(location_id=plan.location_id), store)
        await reply_chunks(c.message, f"Филиал: {short_title(plan.location_id)}\n{plan.client}, {plan.time}\n{result}")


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
