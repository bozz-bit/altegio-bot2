"""Привязка отчёта к явно выбранной записи; без внешних вызовов."""
import copy
import re
from datetime import date, datetime

from altegio import Altegio, AltegioError, Appointment, same_name
from schemas import Report
from price_book import identity as service_identity
from service_descriptions import is_zone_description
from name_matching import corroborated_name, service_agrees,corroborated_time


async def match_report(parsed: dict, alt: Altegio, today: date) -> Appointment | None:
    """Имя/дата/время из проверенной схемы → единственная подтверждённая запись.

    ИИ не выбирает ID клиента и не получает весь список клиентов.
    Без имени поиск не выполняется; неоднозначность никогда не разрешается наугад.
    """
    report = Report.model_validate(parsed)
    if not report.client:
        return None
    day = today
    if report.report_date:
        rd = report.report_date
        try:
            if rd.year:
                day = date(rd.year, rd.month, rd.day)
            else:
                days = []
                for year in range(today.year - 8, today.year + 1):
                    try:
                        candidate = date(year, rd.month, rd.day)
                    except ValueError:
                        continue
                    if candidate <= today:
                        days.append(candidate)
                day = max(days)
        except ValueError:
            raise AltegioError("Уточните дату текущего визита: такой даты нет в календаре.") from None
    if day > today:
        raise AltegioError("Дата текущего визита ещё не наступила. Уточните дату отчёта.")
    rows = await alt.list_confirmed_appointments(day)
    found = [row for row in rows if same_name(row.client_name, report.client)
             and (not report.time or row.dt.strftime("%H:%M") == datetime.strptime(report.time, "%H:%M").strftime("%H:%M"))]
    if not found:
        named=[row for row in rows if same_name(row.client_name,report.client)]
        if len(named)==1:
            # The only confirmed visit of this client that day: masters often write the time
            # they actually started (9:30 for a 09:00 booking), so the report time is not proof against it.
            found=named
    if not found and not any(same_name(row.client_name,report.client) for row in rows):
        found=[row for row in rows if corroborated_name(parsed,row)]
    if len(found)>1:
        narrowed=[row for row in found if service_agrees(parsed,row)]
        if len(narrowed)==1:
            found=narrowed
    if not found:
        raise AltegioError(f"За {day:%d.%m.%Y} не найдена подходящая подтверждённая запись. Уточните имя, дату текущего визита или филиал.")
    if len(found) != 1:
        options = "; ".join(f"{row.dt:%H:%M} — {row.team_member_name or 'мастер не указан'}" for row in found[:5])
        raise AltegioError(f"Найдено несколько записей: {options}. Укажите время текущего визита; при совпадении времени выберите запись через «Записи за день».")
    return found[0]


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
    if result.get("client") and not same_name(result["client"], appointment.client_name) and not corroborated_name(result,appointment):
        questions.append("Имя в отчёте отличается от выбранного клиента. Выберите правильную запись.")
    else:
        result["client"] = appointment.client_name
    if (result.get("time") and datetime.strptime(result["time"], "%H:%M").strftime("%H:%M") != appointment.dt.strftime("%H:%M")
            and not corroborated_time(result,appointment) and not same_name(result.get("client") or "", appointment.client_name)):
        questions.append("Время в отчёте отличается от выбранной записи. Выберите правильную запись.")
    else:
        result["time"] = appointment.dt.strftime("%H:%M")
        resolved_time_questions = {
            "во сколько был текущий визит", "укажите время текущего визита",
            "какое время текущего визита", "во сколько был визит",
        }
        questions[:] = [q for q in questions if " ".join(q.casefold().strip(" .?!").split()) not in resolved_time_questions]
    rd = result.get("report_date")
    actual_date = appointment_context(appointment)["report_date"]
    if rd and (rd["day"] != actual_date["day"] or rd["month"] != actual_date["month"] or (rd.get("year") and rd["year"] != actual_date["year"])):
        questions.append("Дата отчёта отличается от выбранной записи. Выберите правильный день.")
    else:
        result["report_date"] = actual_date
    if not result.get("membership_purchase") and not result.get("membership_visit") and not result.get("main_services") and appointment.services and all(s["price"] is not None for s in appointment.services):
        result["main_services"] = appointment_context(appointment)["main_services"]
    # Короткое «по акции всё тело» сверяем с полным названием единственной услуги.
    # Совпадение цены само по себе не разрешает подменять другую услугу.
    services = result.get("main_services") or []
    if not result.get('membership_purchase') and not result.get('membership_visit') and len(services) == len(appointment.services) == 1:
        reported, actual = services[0], appointment.services[0]
        actual_kind = service_identity(actual['name'])
        zone_title=r'(?:зона\s*)?(?:xl|хл|хl|xл|l|л|m|м|s|с)'
        if (actual_kind and actual_kind[0]=='zone' and service_identity(reported['name'])==actual_kind
                and reported['price']==actual['price'] and re.fullmatch(zone_title,reported['name'],re.I)
                and re.fullmatch(zone_title,actual['name'],re.I)):
            result['main_services']=appointment_context(appointment)['main_services']
        if (actual_kind and actual_kind[0] == 'complex' and is_zone_description(reported['name'])
                and reported['price'] == actual['price']):
            result['service_description'] = reported['name']
            result['main_services'] = appointment_context(appointment)['main_services']
            services = result['main_services']
    if result.get("promo") and len(services) == len(appointment.services) == 1:
        reported, actual = services[0], appointment.services[0]
        words = lambda name: set(re.findall(r"[а-яa-z]+", name.casefold().replace("ё", "е")))
        reported_words = words(reported["name"]) - {"по", "акция", "акции"}
        actual_words = words(actual["name"])
        if reported["price"] == actual["price"] and "акция" in actual_words and reported_words <= actual_words:
            result["main_services"] = appointment_context(appointment)["main_services"]
    return result
