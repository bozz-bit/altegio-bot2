"""Привязка отчёта к явно выбранной записи; без внешних вызовов."""
import copy
import re
from datetime import datetime

from altegio import Appointment, same_name


def is_no_show_command(text: str) -> bool:
    normalized = " ".join(text.casefold().replace("ё", "е").strip(" .!?\n").split())
    return bool(re.fullmatch(r"(?:(?:поставь|поставить|ставить|отметь|отметить)\s+)?(?:не\s*пришел|не\s*пришла|неявка)", normalized))


def appointment_context(appointment: Appointment) -> dict:
    return {"client": appointment.client_name, "time": appointment.dt.strftime("%H:%M"),
            "report_date": {"day": appointment.dt.day, "month": appointment.dt.month, "year": appointment.dt.year},
            "main_services": [{"name": s["name"], "price": s["price"]} for s in appointment.services if s["price"] is not None]}


def bind_report(parsed: dict, appointment: Appointment) -> dict:
    result = copy.deepcopy(parsed)
    questions = result.setdefault("questions", [])
    if result.get("client") and not same_name(result["client"], appointment.client_name):
        questions.append("Имя в отчёте отличается от выбранного клиента. Выберите правильную запись.")
    else:
        result["client"] = appointment.client_name
    if result.get("time") and datetime.strptime(result["time"], "%H:%M").strftime("%H:%M") != appointment.dt.strftime("%H:%M"):
        questions.append("Время в отчёте отличается от выбранной записи. Выберите правильную запись.")
    else:
        result["time"] = appointment.dt.strftime("%H:%M")
    rd = result.get("report_date")
    actual_date = appointment_context(appointment)["report_date"]
    if rd and (rd["day"] != actual_date["day"] or rd["month"] != actual_date["month"] or (rd.get("year") and rd["year"] != actual_date["year"])):
        questions.append("Дата отчёта отличается от выбранной записи. Выберите правильный день.")
    else:
        result["report_date"] = actual_date
    if not result.get("membership_visit") and not result.get("main_services") and appointment.services and all(s["price"] is not None for s in appointment.services):
        result["main_services"] = appointment_context(appointment)["main_services"]
    return result
