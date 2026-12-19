"""Отчёт → JSON → проверенный план → личное подтверждение → Altegio."""
import asyncio
import logging
import os
import json
import hashlib
from datetime import date, datetime, timedelta
from dataclasses import asdict
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.filters import Command, CommandStart  # noqa: E402
from aiogram.exceptions import TelegramAPIError  # noqa: E402
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup, BotCommand, MenuButtonCommands  # noqa: E402

from altegio import Altegio, AltegioError, Appointment, same_name  # noqa: E402
from executor import execute, execute_no_show, prepare_plan  # noqa: E402
from ai_fallback import AIUnavailable
from report_parser import ReportInputError, parse_report, report_messages  # noqa: E402
from clarifications import questions_for_user  # noqa: E402
from rules import build_plan  # noqa: E402
from storage import Store  # noqa: E402
from locations import LOCATIONS, LOCATION_IDS, PAGE_COUNT, short_title  # noqa: E402
from appointment_menu import keyboard as appointments_keyboard, card as appointment_card  # noqa: E402
from visit_flow import bind_report, is_no_show_command, match_report  # noqa: E402
from learning import memory_context, save_learning  # noqa: E402
from loyalty_view import is_loyalty_request, read_loyalty  # noqa: E402
from watch_menu import WATCH, INBOX, register_watch  # noqa: E402
from auto_closing import AUTO, AutoCloser, AutoQueue  # noqa: E402
from booking_policy import client_books_self  # noqa: E402

ALLOWED = {int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip()}
WATCH_OWNER = int(os.getenv('TELEGRAM_REPORT_OWNER_ID','0') or '0') or (next(iter(ALLOWED)) if len(ALLOWED)==1 else 0)
LOCAL_TZ = ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))
dp = Dispatcher()
store = None
auto_closer = None
# Один процесс бота. Сериализуем отчёты одного пользователя/чата, чтобы поздний
# ответ ИИ по старому отчёту не восстановил устаревшее подтверждение.
locks = {}
CHOOSE_LOCATION = "🏥 Выбрать филиал"
NEW_REPORT = "📝 Новый отчёт"
APPOINTMENTS = "📋 Записи за день"
MEMORY = "🧠 Память"
PRICES = "💰 Прайс абонементов"
MAIN_MENU = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=CHOOSE_LOCATION), KeyboardButton(text=APPOINTMENTS)], [KeyboardButton(text=NEW_REPORT), KeyboardButton(text=MEMORY)], [KeyboardButton(text=PRICES), KeyboardButton(text=AUTO)], [KeyboardButton(text=WATCH), KeyboardButton(text=INBOX)]], resize_keyboard=True, is_persistent=True, one_time_keyboard=False, input_field_placeholder="Выберите действие или пришлите отчёт")


def locations_keyboard(owner: int, chat: int, page: int = 0):
    if page < 0 or page >= PAGE_COUNT:
        raise ValueError("Нет такой страницы филиалов.")
    selected = store.get_location(owner, chat)
    ordered = sorted(LOCATION_IDS, key=lambda location: location != selected)
    rows, pair = [], []
    for location in ordered:
        title = short_title(location)
        button = InlineKeyboardButton(text=("✅ " if location == selected else "") + title,
                                      callback_data=f"branch:{owner}:{chat}:{location}")
        # Длинные адреса оставляем в полную ширину, короткие названия — по два.
        if len(title) > 30 or location == selected:
            if pair:
                rows.append(pair)
                pair = []
            rows.append([button])
        else:
            pair.append(button)
            if len(pair) == 2:
                rows.append(pair)
                pair = []
    if pair:
        rows.append(pair)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def locations_prompt(owner: int, chat: int, page: int = 0):
    selected = store.get_location(owner, chat)
    prefix = f"Сейчас выбран: {short_title(selected)}.\n" if selected in LOCATIONS else ""
    return prefix + "Выберите филиал для отчётов. Все филиалы ниже — прокрутите список."


async def show_locations(message: Message):
    await message.answer(locations_prompt(message.from_user.id, message.chat.id),
                         reply_markup=locations_keyboard(message.from_user.id, message.chat.id))


def local_day():
    return datetime.now(LOCAL_TZ).date()


def day_blocker(owner, day):
    if auto_closer is None:
        return None
    auto_closer.queue.import_reports(LOCAL_TZ, auto_closer.owners)
    return auto_closer.queue.days.blocking_day(owner, day.isoformat())


async def wait_for_previous_day(message, owner, day):
    previous = day_blocker(owner, day)
    if previous:
        await message.answer(f'Сначала нужно завершить {date.fromisoformat(previous):%d.%m.%Y} во всех выбранных филиалах. '
                             'Следующая дата пока ожидает. Уточнения доступны во «Входящих отчётах».')
    return bool(previous)


def allowed(user) -> bool:
    return user is not None and user.id in ALLOWED


async def reply_chunks(message, text: str):
    for offset in range(0, len(text), 3500):
        await message.answer(text[offset:offset + 3500])


async def configure_menu(bot):
    try:
        await bot.set_my_commands([
            BotCommand(command='menu',description='Открыть главное меню'),
            BotCommand(command='inbox',description='Входящие отчёты и уточнения'),
            BotCommand(command='branches',description='Выбрать филиал'),
            BotCommand(command='appointments',description='Записи за день'),
            BotCommand(command='new',description='Новый отчёт'),
            BotCommand(command='prices',description='Прайс абонементов'),
            BotCommand(command='watch',description='Группы Telegram'),
            BotCommand(command='auto',description='Автозакрытие'),
            BotCommand(command='memory',description='Общие сохранённые правила'),
            BotCommand(command='table',description='Заполнить таблицы контролера: /table 13.12 или 12.12-14.12'),
        ])
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except TelegramAPIError:
        logging.warning('Не удалось обновить кнопку меню Telegram; /menu остаётся доступна.')


@dp.message(Command('menu'))
@dp.message(F.text.in_({'Меню','меню','🏠 Главное меню'}))
async def menu(m: Message):
    if allowed(m.from_user):
        await m.answer('Главное меню. Выберите действие.',reply_markup=MAIN_MENU)


@dp.callback_query(F.data=='nav:menu')
async def menu_callback(c: CallbackQuery):
    if not allowed(c.from_user) or not isinstance(c.message,Message):
        await c.answer()
        return
    await c.answer()
    await c.message.answer('Главное меню. Выберите действие.',reply_markup=MAIN_MENU)


@dp.message(CommandStart())
async def start(m: Message):
    if not allowed(m.from_user):
        return
    selected = store.get_location(m.from_user.id, m.chat.id)
    if selected in LOCATIONS:
        await m.answer(f"Выбран филиал: {short_title(selected)}.\nПришлите отчёт с именем клиента — запись найду сам. Для другого филиала нажмите «Выбрать филиал».", reply_markup=MAIN_MENU)
        return
    await m.answer("Выберите филиал, затем пришлите отчёт по одному клиенту. На уточнения можно отвечать коротко — отчёт запомню. Для другого клиента нажмите «Новый отчёт».", reply_markup=MAIN_MENU)
    await show_locations(m)


@dp.message(Command("branches", "filials"))
@dp.message(F.text == CHOOSE_LOCATION)
async def choose_location(m: Message):
    if allowed(m.from_user):
        await show_locations(m)


@dp.message(Command("new"))
@dp.message(F.text == NEW_REPORT)
async def new_report(m: Message):
    if not allowed(m.from_user):
        return
    if auto_closer and auto_closer.enabled(m.from_user.id) and m.chat.type=='private' and m.chat.id==m.from_user.id:
        auto_closer.queue.expect_new(m.from_user.id)
        await m.answer('Пришлите новый отчёт. Ранее сохранённые отчёты и уточнения останутся в очереди.',reply_markup=MAIN_MENU)
        return
    async with locks.setdefault((m.from_user.id, m.chat.id), asyncio.Lock()):
        store.clear_draft(m.from_user.id, m.chat.id)
        store.invalidate(m.from_user.id, m.chat.id)
        store.clear_selected_appointment(m.from_user.id, m.chat.id)
        await m.answer("Начнём новый отчёт. Пришлите данные по одному клиенту.", reply_markup=MAIN_MENU)


async def show_memory(message, owner):
    location = 0
    records = store.memories(owner, location, limit=15)
    if not records:
        await message.answer("Общая память всех филиалов пока пуста. Общие пояснения в ответах на вопросы будут запоминаться автоматически; разовые данные клиента — нет.", reply_markup=MAIN_MENU)
        return
    key = store.put_context(owner, message.chat.id, location, "memory", {"ids": [row["id"] for row in records]}, ttl=600)
    text = "Общая память всех филиалов. Последние правила:\n" + "\n".join(f"{index}. «{row['trigger']}»: {row['rule']}" for index, row in enumerate(records, 1))
    text += "\nПамять сохраняется между отчётами и перезапусками. Очистить все свои сохранённые правила: /forget all."
    if len(text) > 3500:
        await reply_chunks(message, text)
        text = "Удалить отдельное правило:"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"Удалить: {row['trigger']}"[:60], callback_data=f"forget:{key}:{row['id']}")] for row in records])
    await message.answer(text, reply_markup=keyboard)


@dp.message(Command("table"))
async def table_command(m: Message):
    """Recount days from Altegio and rewrite them in the controller's Google Sheets."""
    if not allowed(m.from_user):
        return
    from sheet_report import parse_days, fill_day
    try:
        days = parse_days(m.text.partition(' ')[2], datetime.now(LOCAL_TZ).date())
    except ValueError as exc:
        await m.answer(str(exc))
        return
    if not days:
        await m.answer('Укажите дату: /table 13.12 или период /table 12.12-14.12')
        return
    await m.answer(f'Считаю по Altegio и заполняю таблицы: {days[0]:%d.%m}–{days[-1]:%d.%m}…')
    for day in days:
        try:
            report = await fill_day(day)
        except Exception as exc:
            report = f'❌ {day:%d.%m.%Y}: {exc}'
        await reply_chunks(m, report)


@dp.message(Command("prices"))
@dp.message(F.text == PRICES)
async def prices_command(m: Message):
    if not allowed(m.from_user):
        return
    location = store.get_location(m.from_user.id, m.chat.id)
    if location not in LOCATIONS:
        await m.answer("Сначала выберите филиал.", reply_markup=MAIN_MENU)
        return
    try:
        from membership_purchase import catalog
        from price_book import applies, display_lines, zone_formula_lines
        kinds = await catalog(Altegio(location))
        query = m.text.partition(" ")[2].strip().casefold() if m.text.startswith("/prices") else ""
        rows = [k for k in kinds if not k.get("is_archived") and (not query or query in k.get("title", "").casefold())]
        lines = [f"Прайс абонементов Altegio: {short_title(location)}."]
        if any(applies(k) for k in kinds):
            lines.append("Для этой сети применяется прайс, утверждённый по фотографиям.")
            if not query:
                lines.extend(zone_formula_lines())
            lines.append("Готовые типы в Altegio, совпадающие с прайсом:")
        lines.extend(display_lines(sorted(rows, key=lambda k: k.get("title", "").casefold())))
        lines.append("Цена берётся автоматически. Для оформления нужен подходящий тип в Altegio.")
        await reply_chunks(m, "\n".join(lines))
    except Exception as exc:
        logging.warning("Price list failed: %s", type(exc).__name__)
        await m.answer("Не удалось загрузить актуальный прайс Altegio. Попробуйте позже.")


@dp.message(Command("memory"))
@dp.message(F.text == MEMORY)
async def memory_command(m: Message):
    if allowed(m.from_user):
        await show_memory(m, m.from_user.id)


@dp.message(Command("forget"))
async def forget_command(m: Message):
    if not allowed(m.from_user):
        return
    location = 0
    value = (m.text or "").partition(" ")[2].strip().casefold()
    if value != "all" and not value.isdigit():
        await m.answer("Откройте «Память» для удаления правила. Очистить все свои сохранённые правила: /forget all.")
        return
    async with locks.setdefault((m.from_user.id, m.chat.id), asyncio.Lock()):
        count = store.forget(m.from_user.id, location, None if value == "all" else int(value))
    await m.answer(f"Удалено правил: {count}.", reply_markup=MAIN_MENU)


@dp.callback_query(F.data.startswith("forget:"))
async def forget_button(c: CallbackQuery):
    if not allowed(c.from_user) or not isinstance(c.message, Message):
        await c.answer("Действие недоступно.", show_alert=True)
        return
    await c.answer()
    owner, chat = c.from_user.id, c.message.chat.id
    async with locks.setdefault((owner, chat), asyncio.Lock()):
        try:
            _, key, identity = c.data.split(":")
            identity = int(identity)
            location = 0
            body = store.context(key, owner, chat, location, "memory")
            if not body or identity not in body["ids"]:
                raise ValueError
            store.forget(owner, location, identity)
            await c.message.edit_reply_markup(reply_markup=None)
            await show_memory(c.message, owner)
        except (ValueError, TypeError):
            await c.message.answer("Меню памяти устарело. Откройте «Память» заново.")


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


async def show_appointments(message: Message, owner: int, day: date):
    location = store.get_location(owner, message.chat.id)
    if location not in LOCATIONS:
        await message.answer("Сначала выберите филиал.", reply_markup=MAIN_MENU)
        return
    try:
        appointments = await Altegio(location_id=location).list_confirmed_appointments(day)
    except AltegioError as exc:
        await message.answer(str(exc), reply_markup=MAIN_MENU)
        return
    except Exception as exc:
        logging.warning("Appointment list failed: %s", type(exc).__name__)
        await message.answer("Не удалось загрузить записи. Попробуйте обновить список позже.", reply_markup=MAIN_MENU)
        return
    rows = [asdict(a) for a in appointments]
    key = store.put_context(owner, message.chat.id, location, "menu", {"day": day.isoformat(), "appointments": rows}, ttl=600)
    text = f"Филиал: {short_title(location)}\nПодтверждённые записи за {day:%d.%m.%Y}: {len(rows)}.\n" + ("Выберите клиента и время." if rows else "Подходящих подтверждённых записей нет.")
    await message.answer(text, reply_markup=appointments_keyboard(rows, key))


@dp.message(Command("appointments", "clients"))
@dp.message(F.text == APPOINTMENTS)
async def appointments_command(m: Message):
    if not allowed(m.from_user):
        return
    day = local_day()
    if m.text.startswith("/") and " " in m.text:
        value = m.text.partition(" ")[2].strip()
        parsed = None
        for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m"):
            try:
                parsed = datetime.strptime(value, fmt).date()
                if fmt == "%d.%m":
                    parsed = parsed.replace(year=day.year)
                break
            except ValueError:
                pass
        if parsed is None:
            await m.answer("Укажите дату, например: /appointments 17.11.2026")
            return
        day = parsed
    async with locks.setdefault((m.from_user.id, m.chat.id), asyncio.Lock()):
        await show_appointments(m, m.from_user.id, day)


async def offer_no_show(message: Message, owner: int, location: int, expected: Appointment):
    if auto_closer and not auto_closer.queue.inbox.location_enabled(owner,location):
        await message.answer('Этот филиал временно исключён из обработки.')
        return
    if await wait_for_previous_day(message, owner, expected.dt.date()):
        return
    current = await Altegio(location_id=location).prepare_no_show(expected)
    if auto_closer and auto_closer.enabled(owner) and message.chat.type=='private' and message.chat.id==owner:
        result=await execute_no_show(current,Altegio(location_id=location),store,
                                     before_write=lambda:not day_blocker(owner,current.dt.date()) and (auto_closer is None or auto_closer.queue.inbox.location_enabled(owner,location)))
        await message.answer(f'Филиал: {short_title(location)}\n{current.client_name}, {current.dt:%d.%m.%Y %H:%M}\n{result}')
        if result.startswith('✅'):
            store.clear_selected_appointment(owner,message.chat.id)
        return
    store.invalidate(owner, message.chat.id)
    store.clear_draft(owner, message.chat.id)
    key = store.put_context(owner, message.chat.id, location, "no_show", {"appointment": asdict(current)}, ttl=600)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить неявку", callback_data=f"absok:{key}"),
        InlineKeyboardButton(text="Отмена", callback_data=f"absno:{key}")]])
    await message.answer(f"Филиал: {short_title(location)}\n{appointment_card(current)}\n\nПоставить «не пришёл»? Отчёт для этого не нужен.", reply_markup=kb)


@dp.callback_query(F.data.startswith(("apage:", "aday:", "select:", "report:", "miss:", "absok:", "absno:")))
async def on_appointment(c: CallbackQuery):
    if not allowed(c.from_user) or not isinstance(c.message, Message):
        await c.answer("Действие недоступно.", show_alert=True)
        return
    await c.answer()
    owner, chat = c.from_user.id, c.message.chat.id
    async with locks.setdefault((owner, chat), asyncio.Lock()):
        parts = c.data.split(":")
        action, key = parts[0], parts[1]
        location = store.get_location(owner, chat)
        kind = "menu" if action in ("apage", "aday", "select") else "no_show" if action in ("absok", "absno") else "card"
        body = store.context(key, owner, chat, location, kind, claim=action in ("absok", "absno"))
        if body is None or location not in LOCATIONS:
            await c.message.answer("Список или подтверждение устарели. Откройте «Записи за день» заново.")
            return
        if auto_closer and not auto_closer.queue.inbox.location_enabled(owner,location):
            await c.message.answer('Этот филиал временно исключён из обработки.')
            return
        try:
            if action == "apage":
                await c.message.edit_reply_markup(reply_markup=appointments_keyboard(body["appointments"], key, int(parts[2])))
            elif action == "aday":
                day = local_day() if parts[2] == "today" else date.fromisoformat(body["day"]) + timedelta(days=int(parts[2]))
                await show_appointments(c.message, owner, day)
            elif action == "select":
                index = int(parts[2])
                if index < 0 or index >= len(body["appointments"]):
                    raise ValueError
                expected = Appointment(**body["appointments"][index])
                current = await Altegio(location_id=location).validate_actionable(expected)
                store.select_appointment(owner, chat, location, asdict(current))
                card_key = store.put_context(owner, chat, location, "card", {"appointment": asdict(current)})
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="📝 Отчёт по визиту", callback_data=f"report:{card_key}"),
                    InlineKeyboardButton(text="Не пришёл", callback_data=f"miss:{card_key}")]])
                await c.message.answer(f"Филиал: {short_title(location)}\n{appointment_card(current)}\n\nПришлите отчёт или отметьте неявку.", reply_markup=kb)
            elif action == "absno":
                await c.message.edit_reply_markup(reply_markup=None)
                await c.message.answer("Отменено. Статус не изменён.")
            else:
                expected = Appointment(**body["appointment"])
                selected = store.get_selected_appointment(owner, chat, location)
                if selected is None or selected["id"] != expected.id:
                    raise AltegioError("Уже выбрана другая запись. Откройте нужную карточку заново.")
                if action == "report":
                    await c.message.answer("Пришлите отчёт для выбранной записи. Имя, время и услуги возьму из Altegio, если их нет в тексте.", reply_markup=MAIN_MENU)
                elif action == "miss":
                    await offer_no_show(c.message, owner, location, expected)
                elif action == "absok":
                    if await wait_for_previous_day(c.message, owner, expected.dt.date()):
                        return
                    await c.message.edit_reply_markup(reply_markup=None)
                    result = await execute_no_show(expected, Altegio(location_id=location), store,
                                                   before_write=lambda:not day_blocker(owner,expected.dt.date()) and (auto_closer is None or auto_closer.queue.inbox.location_enabled(owner,location)))
                    await c.message.answer(f"Филиал: {short_title(location)}\n{expected.client_name}, {expected.dt:%d.%m.%Y %H:%M}\n\n{result}")
                    if result.startswith("✅"):
                        store.clear_selected_appointment(owner, chat)
        except AltegioError as exc:
            await c.message.answer(str(exc))
        except (ValueError, IndexError, KeyError, TypeError):
            await c.message.answer("Не удалось проверить выбранную запись. Обновите список клиентов.")
        except Exception as exc:
            logging.warning("Appointment action failed: %s", type(exc).__name__)
            await c.message.answer("Не удалось завершить действие. Проверьте запись в Altegio перед повтором.")


@dp.message(Command('auto'))
@dp.message(F.text==AUTO)
async def automatic_mode(m: Message):
    if not allowed(m.from_user) or m.from_user.id!=WATCH_OWNER or m.chat.type!='private' or m.chat.id!=m.from_user.id or auto_closer is None:
        return
    value=(m.text or '').partition(' ')[2].strip().casefold() if (m.text or '').startswith('/auto') else ''
    if value in ('on','вкл','off','выкл'):
        enabled=value in ('on','вкл')
        auto_closer.queue.enable(m.from_user.id,enabled)
        if enabled:
            store.invalidate(m.from_user.id,m.chat.id)
        await m.answer('Автозакрытие включено. Понятные отчёты закрываю после сверки, спорные — после вашего ответа.' if enabled else 'Автозакрытие приостановлено. Уже начатую операцию завершу; новые визиты не начну.',reply_markup=MAIN_MENU)
        return
    state='включено' if auto_closer.enabled(m.from_user.id) else 'выключено'
    await m.answer(f'Автозакрытие {state}.\n/auto on — включить\n/auto off — приостановить\nИстория отчётов и ответы сохраняются. Дневной итог придёт после сверки всех отчётов и записей.',reply_markup=MAIN_MENU)


@dp.message(Command('restore_inbox'))
async def restore_inbox(m:Message):
    if not allowed(m.from_user) or not auto_closer or m.chat.type!='private' or m.chat.id!=m.from_user.id:
        return
    auto_closer.queue.restore_inbox(m.from_user.id)
    await m.answer('Архив входящих восстановлен. Оплаты и выполненные визиты повторно не проводятся.',reply_markup=MAIN_MENU)


register_watch(dp,lambda:store,lambda user:allowed(user) and user.id==WATCH_OWNER,LOCATIONS,short_title,locks,local_day,LOCAL_TZ,
               lambda message:handle_report(message),lambda:auto_closer)


@dp.message(F.text)
async def on_report(m: Message):
    if not allowed(m.from_user):
        return
    if auto_closer and await auto_closer.route(m):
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
    if auto_closer and not auto_closer.queue.inbox.location_enabled(m.from_user.id,location_id):
        await m.answer('Этот филиал временно исключён из обработки.')
        return
    today = local_day()
    selected = store.get_selected_appointment(m.from_user.id, m.chat.id, location_id)
    appointment = Appointment(**selected) if selected else None
    if is_no_show_command(m.text):
        if appointment is None:
            await m.answer("Сначала выберите клиента в «Записи за день».", reply_markup=MAIN_MENU)
        else:
            try:
                await offer_no_show(m, m.from_user.id, location_id, appointment)
            except AltegioError as exc:
                await m.answer(str(exc))
        return
    if " ".join(m.text.strip(" .!?\n").casefold().replace("ё", "е").split()) in {"нет отчета", "отчета нет"}:
        if appointment is None:
            await m.answer("Сначала выберите клиента в «Записи за день».", reply_markup=MAIN_MENU)
        else:
            card_key = store.put_context(m.from_user.id, m.chat.id, location_id, "card", {"appointment": asdict(appointment)})
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Не пришёл", callback_data=f"miss:{card_key}")]])
            await m.answer("Без отчёта запись оставляю без изменений. Если клиент не пришёл, нажмите кнопку ниже; если отчёт будет позже — пришлите его позже.", reply_markup=kb)
        return
    store.invalidate_no_show(m.from_user.id, m.chat.id)
    history = store.get_draft(m.from_user.id, m.chat.id, location_id, today) or []
    if is_loyalty_request(m.text):
        if appointment is None:
            await m.answer("Сначала пришлите отчёт с именем клиента или выберите его запись. После этого смогу проверить лояльность в Altegio.")
            return
        try:
            snapshot = await read_loyalty(Altegio(location_id=location_id), appointment)
        except AltegioError as exc:
            await m.answer("Проверка Altegio: " + str(exc))
            return
        except Exception as exc:
            logging.warning("Loyalty read failed: %s", type(exc).__name__)
            await m.answer("Не удалось получить лояльность из Altegio. Повторите проверку позже. Ничего не изменено.")
            return
        if history:
            try:
                updated_history = report_messages(m.text, history)
            except ReportInputError as exc:
                await m.answer(str(exc), reply_markup=MAIN_MENU)
                return
            store.save_draft(m.from_user.id, m.chat.id, location_id,
                             updated_history + [{"role": "assistant", "content": snapshot}], today)
            store.learn(m.from_user.id, location_id, "лояльность", "Просьба посмотреть лояльность означает проверку фактических остатков в Altegio, а не запрос сумм у пользователя.",
                        "lookup_preference", hashlib.sha256(m.text.encode()).hexdigest())
        await reply_chunks(m, snapshot)
        return
    try:
        messages = report_messages(m.text, history)
        # Human date hints are resolved locally before spending tokens.
        target_day=AutoQueue.report_day(m.text, appointment.dt.date() if appointment else today, history)
        if await wait_for_previous_day(m,m.from_user.id,target_day):
            store.save_draft(m.from_user.id,m.chat.id,location_id,messages,today)
            return
        # Имя из предыдущей карточки не должно попадать в новый отчёт через ИИ.
        # Недостающие данные текущей записи подставляются кодом после поиска.
        memories = memory_context(store, m.from_user.id, location_id, m.text, history)
        from parser_cache import CachedParser
        parsed = await CachedParser(store.db,parser=parse_report)(m.text,owner=m.from_user.id,location=location_id,history=history,memories=memories)
        learned = save_learning(store, m.from_user.id, location_id, parsed, m.text, history,
                                names=[appointment.client_name, appointment.team_member_name] if appointment else [])
        if learned:
            await m.answer(f"🧠 Запомнил новых уточнений: {learned}. Их можно посмотреть и удалить кнопкой «Память».")
        if appointment and ((parsed.get("client") and not same_name(parsed["client"], appointment.client_name))
                            or (parsed.get("time") and datetime.strptime(parsed["time"], "%H:%M").strftime("%H:%M") != appointment.dt.strftime("%H:%M"))):
            store.clear_selected_appointment(m.from_user.id, m.chat.id)
            appointment = None
        if appointment is None and parsed.get("client"):
            try:
                appointment = await match_report(parsed, Altegio(location_id=location_id), today)
                if appointment:
                    store.select_appointment(m.from_user.id, m.chat.id, location_id, asdict(appointment))
            except AltegioError as exc:
                parsed = dict(parsed, questions=[*parsed.get("questions", []), str(exc)])
        if appointment:
            parsed = bind_report(parsed, appointment)
        from membership_intent import resolve_membership_intent, apply_visit_rules
        original_report = parsed
        parsed=await resolve_membership_intent(parsed,appointment,Altegio(location_id=location_id))
        plan = build_plan(parsed, today, location_id=location_id,
                          skip_next=bool(appointment and appointment.client_id == 0),self_booking=client_books_self(messages))
        apply_visit_rules(plan, original_report, parsed, messages)
        from bonus_balances import clinic_visit_number
        plan.membership_session_is_clinic=clinic_visit_number(messages)
        if appointment:
            plan.appointment_id, plan.client_id = appointment.id, appointment.client_id
        if await wait_for_previous_day(m,m.from_user.id,plan.visit_date):
            store.save_draft(m.from_user.id,m.chat.id,location_id,messages,today)
            return
    except ReportInputError as exc:
        await m.answer(str(exc), reply_markup=MAIN_MENU)
        return
    except AIUnavailable as exc:
        text = str(exc) + " Отчёт сохранён; для повтора напишите «Повтори». Ничего не изменено."
        store.save_draft(m.from_user.id, m.chat.id, location_id, messages + [{"role": "assistant", "content": text}], today)
        await m.answer(text, reply_markup=MAIN_MENU)
        return
    except Exception as exc:
        logging.warning("Report parsing stopped: %s", type(exc).__name__)
        await m.answer("Не удалось разобрать сообщение. Ничего не выполнено. Повторите его чуть позже; предыдущие уточнения сохранены. Чтобы начать заново, нажмите «Новый отчёт».", reply_markup=MAIN_MENU)
        return
    if plan.unsupported_operation:
        text = "В отчёте указана оплата покупки абонемента. Проведение такой оплаты пока не подключено, поэтому визит и деньги не изменены. Проверяю существующие абонементы и сертификаты клиента ниже."
        if appointment:
            try:
                snapshot = await read_loyalty(Altegio(location_id=location_id), appointment)
                text += "\n\n" + snapshot
            except AltegioError as exc:
                text += "\nПроверка Altegio: " + str(exc)
            except Exception as exc:
                logging.warning("Loyalty read failed: %s", type(exc).__name__)
                text += "\nНе удалось получить лояльность из Altegio."
        store.save_draft(m.from_user.id, m.chat.id, location_id, messages + [{"role": "assistant", "content": text}], today)
        await reply_chunks(m, text)
        return
    if plan.questions:
        questions = questions_for_user(plan)
        question_text = "\n".join(f"{index}. {question}" for index, question in enumerate(questions, 1))
        store.save_draft(m.from_user.id, m.chat.id, location_id,
                         messages + [{"role": "assistant", "content": question_text}], today)
        await m.answer(f"Филиал: {short_title(location_id)}\nНужно уточнить:\n{question_text}\n\nОтветьте одним сообщением — повторять отчёт не нужно. Для другого клиента нажмите «Новый отчёт».", reply_markup=MAIN_MENU)
        return
    try:
        await m.answer("Отчёт разобран. Проверяю оплату, абонемент и следующее окно в Altegio…")
        details = await prepare_plan(plan, Altegio(location_id=location_id),store=store)
    except AltegioError as exc:
        store.save_draft(m.from_user.id, m.chat.id, location_id,
                         messages + [{"role": "assistant", "content": str(exc)}], today)
        await m.answer(str(exc) + "\nНичего не изменено.", reply_markup=MAIN_MENU)
        return
    except Exception as exc:
        logging.warning("Plan preparation stopped: %s", type(exc).__name__)
        await m.answer("Не удалось проверить план в Altegio. Ничего не изменено. Пришлите отчёт повторно чуть позже.")
        return
    store.clear_draft(m.from_user.id, m.chat.id)
    try:
        key = store.put(m.from_user.id, m.chat.id, json.dumps(messages, ensure_ascii=False), plan, today)
    except ValueError as exc:
        await m.answer(str(exc))
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"ok:{key}"),
        InlineKeyboardButton(text="✖ Отмена", callback_data=f"no:{key}"),
    ]])
    lines = "\n".join(f"{i}. {s.text}" for i, s in enumerate(plan.steps, 1))
    if plan.service_description:
        actual = '; '.join(f"{s['name']} — {s['price']:,}".replace(',', ' ') for s in plan.reported_services)
        lines += f"\nОписание в отчёте: «{plan.service_description}».\nОплачиваем услугу записи Altegio: {actual}."
    preview = f"Филиал: {short_title(location_id)}\n{plan.client}, {plan.visit_date:%d.%m.%Y} {plan.time}\nСуммы — в валюте выбранного филиала, без конвертации.\n{lines}\n" + "\n".join(details)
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
    if auto_closer and auto_closer.enabled(c.from_user.id):
        await c.answer('Включено автозакрытие. Старое подтверждение больше не используется.',show_alert=True)
        return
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
        if auto_closer and not auto_closer.queue.inbox.location_enabled(c.from_user.id,plan.location_id):
            await c.message.answer('Этот филиал временно исключён из обработки.')
            return
        if await wait_for_previous_day(c.message,c.from_user.id,plan.visit_date):
            return
        await c.message.answer("Выполняю подтверждённый план…")
        result = await execute(plan, Altegio(location_id=plan.location_id), store,
                               before_write=lambda:not day_blocker(c.from_user.id,plan.visit_date) and (auto_closer is None or auto_closer.queue.inbox.location_enabled(c.from_user.id,plan.location_id)))
        await reply_chunks(c.message, f"Филиал: {short_title(plan.location_id)}\n{plan.client}, {plan.time}\n{result}")


async def main():
    global store, auto_closer
    if not ALLOWED:
        raise RuntimeError("Заполните ALLOWED_USER_IDS: без списка разрешённых пользователей бот не запускается.")
    from report_parser import claude_enabled, gateway_enabled
    if not (claude_enabled() or gateway_enabled()):
        raise RuntimeError("Добавьте ANTHROPIC_API_KEY (Claude) или TS_API_KEY (шлюз alem) в локальный .env.")
    logging.basicConfig(level=logging.INFO)
    # Не логируем отчёты, телефон клиента и сырые ответы внешних API.
    store = Store(os.getenv("BOT_DB_PATH", "data/bot.sqlite3"))
    try:
        async with Bot(os.environ["TELEGRAM_BOT_TOKEN"]) as bot:
            await configure_menu(bot)
            from report_watch import run_watcher
            from clarification_photo import ClarificationPhotos
            from report_watch import ReportInbox
            photos=ClarificationPhotos(ReportInbox(store.db),LOCAL_TZ)
            auto_closer=AutoCloser(store,bot,ALLOWED & {WATCH_OWNER},LOCAL_TZ,photos=photos)
            watcher=asyncio.create_task(run_watcher(store,bot,ALLOWED & {WATCH_OWNER},photos=photos))
            automatic=asyncio.create_task(auto_closer.run())
            from sheet_report import run_daily as run_sheet_report
            sheets=asyncio.create_task(run_sheet_report(store,bot,ALLOWED & {WATCH_OWNER},LOCAL_TZ))
            try:
                await dp.start_polling(bot)
            finally:
                watcher.cancel()
                automatic.cancel()
                sheets.cancel()
                await asyncio.gather(watcher,automatic,sheets,return_exceptions=True)
    finally:
        store.close()


if __name__ == "__main__":
    asyncio.run(main())
