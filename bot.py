"""Telegram-бот: отчёт косметолога -> разбор -> проверка -> кнопка «Подтвердить» -> Altegio."""
import asyncio
import logging
import os
import uuid
from datetime import date

from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.filters import CommandStart  # noqa: E402
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message  # noqa: E402

from altegio import Altegio  # noqa: E402
from executor import execute  # noqa: E402
from report_parser import parse_report  # noqa: E402
from rules import build_plan  # noqa: E402

ALLOWED = {int(x) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip()}
dp = Dispatcher()
alt = Altegio()
pending = {}  # key -> Plan


@dp.message(CommandStart())
async def start(m: Message):
    await m.answer("Пришлите отчёт по одному клиенту. Я разберу его и покажу, что собираюсь сделать.")


@dp.message(F.text)
async def on_report(m: Message):
    if ALLOWED and m.from_user.id not in ALLOWED:
        return
    try:
        parsed = await parse_report(m.text)
        plan = build_plan(parsed, date.today())
    except Exception as e:  # noqa: BLE001
        logging.exception("parse failed")
        await m.answer(f"Не смог разобрать отчёт: {e}")
        return
    if plan.questions:
        await m.answer("Нужно уточнить, ничего не делаю:\n- " + "\n- ".join(plan.questions))
        return
    key = uuid.uuid4().hex[:8]
    pending[key] = plan
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"ok:{key}"),
        InlineKeyboardButton(text="✖ Отмена", callback_data=f"no:{key}"),
    ]])
    lines = "\n".join(f"{i}. {s.text}" for i, s in enumerate(plan.steps, 1))
    await m.answer(f"{plan.client}, {plan.visit_date:%d.%m} {plan.time}\n{lines}", reply_markup=kb)


@dp.callback_query(F.data.startswith(("ok:", "no:")))
async def on_button(c: CallbackQuery):
    action, key = c.data.split(":")
    plan = pending.pop(key, None)  # pop защищает от двойного нажатия
    if plan is None:
        await c.answer("Уже обработано")
        return
    if action == "no":
        await c.message.edit_text("Отменено.")
        return
    await c.message.edit_text("Выполняю...")
    result = await execute(plan, alt)
    await c.message.edit_text(f"{plan.client}, {plan.time}\n{result}")


async def main():
    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(Bot(os.environ["TELEGRAM_BOT_TOKEN"]))


if __name__ == "__main__":
    asyncio.run(main())
