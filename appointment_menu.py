"""Карточки записей без телефонов и клиентских комментариев."""
from math import ceil

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from altegio import Appointment

PAGE_SIZE = 8
STATUS = {0: "ожидает", 2: "подтверждена", 1: "пришла", -1: "не пришёл"}


def keyboard(appointments: list[dict], key: str, page: int = 0):
    pages = max(1, ceil(len(appointments) / PAGE_SIZE))
    if not 0 <= page < pages:
        raise ValueError("Нет такой страницы записей.")
    rows = []
    for index in range(page * PAGE_SIZE, min(len(appointments), (page + 1) * PAGE_SIZE)):
        appointment = Appointment(**appointments[index])
        label = f"{appointment.dt:%H:%M} · {appointment.client_name}"
        if appointment.team_member_name:
            label += f" · {appointment.team_member_name}"
        if appointment.attendance in (1, -1):
            label = ("✅ " if appointment.attendance == 1 else "🚫 ") + label
        rows.append([InlineKeyboardButton(text=label[:90], callback_data=f"select:{key}:{index}")])
    nav = []
    if page:
        nav.append(InlineKeyboardButton(text="⬅ Назад", callback_data=f"apage:{key}:{page-1}"))
    if page + 1 < pages:
        nav.append(InlineKeyboardButton(text="Далее ➡", callback_data=f"apage:{key}:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="← День", callback_data=f"aday:{key}:-1"),
                 InlineKeyboardButton(text="Сегодня", callback_data=f"aday:{key}:today"),
                 InlineKeyboardButton(text="День →", callback_data=f"aday:{key}:1")])
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data=f"aday:{key}:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def card(appointment: Appointment) -> str:
    services = ", ".join(s["name"] for s in appointment.services) or "не указаны"
    return (f"{appointment.client_name}, {appointment.dt:%d.%m.%Y %H:%M}\n"
            f"Мастер: {appointment.team_member_name or 'не указан'}\n"
            f"Услуги: {services}\nСтатус: {STATUS.get(appointment.attendance, 'неизвестен')}")
