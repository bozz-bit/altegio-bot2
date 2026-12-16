"""Altegio: записи, расписание, неявка и закрытие (VisitClosing).

Авторизация (из документации): заголовки
  Authorization: Bearer <partner_token>, User <user_token>
  Accept: application/vnd.api.v2+json
Базовый адрес: https://api.alteg.io/api/v1
"""
import os
import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from visit_closing import VisitClosing


BASE = "https://api.alteg.io/api/v1"
LOCATION_ID = int(os.getenv("ALTEGIO_LOCATION_ID", "1309808"))
WAITING_LIST_ID = os.getenv("WAITING_LIST_TEAM_MEMBER_ID")


class AltegioError(RuntimeError):
    """Сообщение без токенов, контактов и сырого ответа API; можно показать в боте."""


def same_name(first: str, second: str) -> bool:
    first, second = " ".join(first.casefold().split()), " ".join(second.casefold().split())
    # "Хакимов Сардорбек" in a report and "Сардорбек Хакимов" in Altegio are the same person.
    return bool(first and second) and (first == second or first.startswith(second + " ") or second.startswith(first + " ")
                                       or sorted(first.split()) == sorted(second.split()))


@dataclass
class Appointment:
    id: int
    client_id: int
    client_name: str
    phone: str
    team_member_id: int
    service_id: int
    service_title: str
    location_id: int = 0
    starts_at: str = ""
    team_member_name: str = ""
    services: list[dict] = field(default_factory=list)
    attendance: int | None = None
    visit_id: int = 0
    deleted: bool = False
    has_payments: bool = False
    receipt_printed: bool = False
    payment_check_complete: bool = False

    @property
    def dt(self):
        return datetime.fromisoformat(self.starts_at).replace(tzinfo=None)


@dataclass
class Prepared:
    """Результат read-only проверок перед первым изменением."""
    team_member_id: int
    service: str | None
    dt: object
    uses_waiting_list: bool = False
    # Owner 11.12: a master on the schedule gets the booking even when busy (save_if_busy), never «Лист ожидания».
    overbook: bool = False
    quote: dict | None = None
    summary: list[str] = field(default_factory=list)


class Altegio(VisitClosing):
    def __init__(self, location_id: int | None = None):
        self.location_id = LOCATION_ID if location_id is None else location_id
        if type(self.location_id) is not int or self.location_id <= 0:
            raise ValueError("Некорректный филиал Altegio.")
        self.headers = {
            "Authorization": f"Bearer {os.getenv('ALTEGIO_PARTNER_TOKEN')}, User {os.getenv('ALTEGIO_USER_TOKEN')}",
            "Accept": "application/vnd.api.v2+json",
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, **kw):
        import aiohttp
        if not self.configured():
            raise AltegioError("Доступ бота к Altegio ещё не настроен. После подключения здесь появятся реальные записи.")
        version = kw.pop("api_version", 1)
        if version not in (1, 2):
            raise AltegioError("Неподдерживаемая версия API.")
        base = BASE if version == 1 else "https://api.alteg.io/api/v2"
        try:
            async with aiohttp.ClientSession(headers=self.headers, timeout=aiohttp.ClientTimeout(total=25)) as s:
                async with s.request(method, f"{base}{path}", allow_redirects=False, **kw) as response:
                    if response.status in (401, 403):
                        raise AltegioError("Altegio не разрешил доступ. Проверьте ключи и права на выбранный филиал.")
                    if response.status >= 300:
                        raise AltegioError(f"Altegio вернул ошибку {response.status}. Повтор автоматически не выполняется.")
                    data = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise AltegioError("Не удалось получить подтверждённый ответ Altegio. Проверьте результат в Altegio перед повтором изменения.") from None
        if not isinstance(data, dict) or data.get("success") is False or "data" not in data:
            raise AltegioError("Altegio вернул неподтверждённый или неподдерживаемый ответ.")
        return data

    @staticmethod
    def configured():
        return bool(os.getenv("ALTEGIO_PARTNER_TOKEN", "").strip() and os.getenv("ALTEGIO_USER_TOKEN", "").strip())

    def _appointment(self, raw: dict) -> Appointment:
        try:
            if int(raw.get("company_id", raw.get("location_id", 0))) != self.location_id:
                raise ValueError
            client = raw.get("client") or {}
            staff = raw.get("staff", raw.get("team_member")) or {}
            name = client.get("display_name") or " ".join(str(client.get(k) or "").strip() for k in ("name", "surname", "middle_name")).strip()
            services = []
            for service in raw.get("services") or []:
                price = None
                try:
                    value = Decimal(str(service["cost"]))
                    if value.is_finite() and value >= 0 and value == value.to_integral_value():
                        price = int(value)
                except (KeyError, InvalidOperation):
                    pass
                services.append({"id": int(service["id"]), "name": str(service.get("title") or "Услуга"), "price": price})
            starts = datetime.fromisoformat(raw.get("datetime") or raw["date"])
            record_id = int(raw["id"])
            if record_id <= 0:
                raise ValueError
            attendance = raw.get("attendance", raw.get("visit_attendance"))
            if type(attendance) is not int or attendance not in (-1, 0, 1, 2):
                attendance = None
            return Appointment(record_id, int(client.get("id") or 0), str(name or "Клиент без имени"), "",
                               int(raw.get("staff_id", raw.get("team_member_id")) or staff.get("id") or 0),
                               services[0]["id"] if services else 0, services[0]["name"] if services else "",
                               location_id=self.location_id, starts_at=starts.isoformat(),
                               team_member_name=str(staff.get("name") or ""), services=services,
                               attendance=attendance, visit_id=int(raw.get("visit_id") or 0), deleted=bool(raw.get("deleted")),
                               has_payments=bool(raw.get("finance_transactions") or raw.get("loyalty_transactions") or raw.get("prepaid_confirmed")),
                               receipt_printed=bool(raw.get("is_sale_bill_printed")),
                               payment_check_complete=isinstance(raw.get("finance_transactions"), list) and isinstance(raw.get("loyalty_transactions"), list))
        except (KeyError, TypeError, ValueError):
            raise AltegioError("Не удалось проверить данные записи Altegio. Ничего не изменено.") from None

    async def list_appointments(self, day: date) -> list[Appointment]:
        result = {}
        for page in range(1, 101):
            payload = await self._request("GET", f"/locations/{self.location_id}/appointments", params={
                "start_date": day.isoformat(), "end_date": day.isoformat(), "page": page, "count": 100, "with_deleted": 0})
            rows = payload["data"]
            if not isinstance(rows, list):
                raise AltegioError("Не удалось прочитать список записей Altegio.")
            if not rows:
                break
            appointments = [self._appointment(row) for row in rows]
            if all(a.id in result for a in appointments):
                raise AltegioError("Altegio повторяет страницу записей; неполный список не показываю.")
            for appointment in appointments:
                result[appointment.id] = appointment
            meta = payload.get("meta") or {}
            total = meta.get("total_count") if isinstance(meta, dict) else None
            if type(total) is not int:
                total = None
            if (isinstance(total, int) and len(result) >= total) or (total is None and len(rows) < 100):
                break
        else:
            raise AltegioError("Слишком много записей за день; список не загружен полностью.")
        return sorted((a for a in result.values() if not a.deleted and a.dt.date() == day), key=lambda a: (a.starts_at, a.id))

    async def get_appointment(self, appointment_id: int) -> Appointment:
        if type(appointment_id) is not int or appointment_id <= 0:
            raise AltegioError("Некорректный номер записи.")
        data = await self._request("GET", f"/locations/{self.location_id}/appointments/{appointment_id}",
                                   params={"include_finance_transactions": 1, "include_loyalty_transactions": 1})
        appointment = self._appointment(data["data"])
        if appointment.id != appointment_id:
            raise AltegioError("Altegio вернул другую запись. Ничего не изменено.")
        return appointment

    async def team_members(self) -> dict[int, str]:
        """Справочник филиала, без контактов и кадровых данных."""
        payload = await self._request("GET", f"/locations/{self.location_id}/team_members", api_version=2,
                                      params={"filter[deleted]": 0, "filter[fired]": 0})
        try:
            rows = payload["data"]
            if not isinstance(rows, list) or payload.get("links", {}).get("next"):
                raise ValueError
            result = {}
            for row in rows:
                key, name = int(row["id"]), row["attributes"]["name"]
                if key <= 0 or not isinstance(name, str) or key in result:
                    raise ValueError
                result[key] = name.strip()
            return result
        except (KeyError, TypeError, ValueError, AttributeError):
            raise AltegioError("Не удалось проверить список мастеров филиала. Список клиентов не расширяю.") from None

    @staticmethod
    def is_waiting_list(name: str) -> bool:
        return " ".join(name.casefold().replace("ё", "е").split()) == "лист ожидания"

    async def working_masters(self, day: date) -> dict[int, str]:
        members, payload = await asyncio.gather(
            self.team_members(),
            self._request("GET", f"/locations/{self.location_id}/team_members/schedule",
                          params={"start_date": (day-timedelta(days=1)).isoformat(), "end_date": day.isoformat()}))
        try:
            if not isinstance(payload["data"], list):
                raise ValueError
            result = {}
            for row in payload["data"]:
                row_day=date.fromisoformat(row['date'])
                if row_day<day-timedelta(days=1) or row_day>day+timedelta(days=1):
                    raise ValueError
                if row_day!=day:
                    continue  # The API can shift inclusive date boundaries by a day.
                key, slots = int(row["staff_id"]), row["slots"]
                if key not in members or not isinstance(slots, list):
                    raise ValueError
                if slots and not members[key]:
                    raise ValueError  # An unnamed working column cannot be classified safely.
                for slot in slots:
                    start = datetime.strptime(slot["from"], "%H:%M")
                    # Конец смены в полночь API может вернуть как 24:00.
                    end = datetime.strptime(slot["to"].replace("24:00", "00:00"), "%H:%M")
                    if start == end and slot["to"] != "24:00":
                        raise ValueError
                if slots and not self.is_waiting_list(members[key]):
                    result[key] = members[key]
            return result
        except (KeyError, TypeError, ValueError):
            raise AltegioError("Не удалось проверить рабочие колонки за день. Список клиентов не расширяю.") from None

    async def list_confirmed_appointments(self, day: date) -> list[Appointment]:
        # Независимые чтения выполняются одновременно; ошибка любого чтения
        # по-прежнему запрещает возврат непроверенного/расширенного списка.
        masters, appointments = await asyncio.gather(self.working_masters(day), self.list_appointments(day))
        return [a for a in appointments
                if a.attendance == 2 and (not masters or a.team_member_id in masters)]

    async def validate_actionable(self, expected: Appointment, statuses=(2,)) -> Appointment:
        """Перечитать статус и расписание; старые кнопки не обходят фильтр."""
        current = await self.get_appointment(expected.id)
        if expected.location_id != self.location_id or (current.client_id, current.dt, current.team_member_id) != (expected.client_id, expected.dt, expected.team_member_id):
            raise AltegioError("Запись изменилась. Обновите список клиентов и выберите её заново.")
        if current.deleted or current.attendance not in statuses:
            raise AltegioError("Запись больше не имеет статуса «подтвердили». Обновите список клиентов.")
        masters = await self.working_masters(current.dt.date())
        if masters and current.team_member_id not in masters:
            raise AltegioError("Эта запись вне рабочих колонок мастеров. Обновите список клиентов.")
        return current

    async def prepare_no_show(self, expected: Appointment, statuses=(2,)) -> Appointment:
        current = await self.validate_actionable(expected, statuses)
        now = datetime.now(ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))).replace(tzinfo=None)
        if current.dt > now:
            raise AltegioError("Время визита ещё не наступило. Неявка не отмечена.")
        if not current.payment_check_complete or current.has_payments or current.receipt_printed:
            raise AltegioError("У записи есть оплаты/списания/чек либо они не проверены. Измените статус вручную в Altegio.")
        group = await self._request("GET", f"/locations/{self.location_id}/attendances/record_{current.id}/appointments", api_version=2)
        rows = group["data"]
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict) or str(rows[0].get("id")) != str(current.id):
            raise AltegioError("Статус затрагивает несколько связанных записей. Проверьте такой визит вручную в Altegio.")
        return current

    async def mark_no_show(self, expected: Appointment, statuses=(2,)) -> None:
        current = await self.prepare_no_show(expected, statuses)
        result = await self._request("POST", f"/locations/{self.location_id}/appointments/{current.id}/attendance", json={"attendance": -1})
        if not isinstance(result["data"], dict) or result["data"].get("attendance") != -1:
            raise AltegioError("Altegio не подтвердил статус «не пришёл». Проверьте результат вручную.")
        verified = await self.get_appointment(current.id)
        if verified.attendance != -1:
            raise AltegioError("Повторная проверка статуса не пройдена. Проверьте Altegio вручную.")

    # Финансовые методы используют проверки и реализацию VisitClosing.
    async def prepare_execution(self, appt: Appointment, plan, *, preview=False) -> Prepared:
        """Только чтение, НИКАКИХ изменений.

        Реализованы обычные оплаты и конечный единый баланс абонемента.
        Акции/сертификаты и неподдержанные сложные визиты блокируются до изменений.
        preview=True создаёт проверенные параметры для личного подтверждения;
        при исполнении требуется совпадение с plan.execution_quote.
        """
        return await super().prepare_execution(appt, plan, preview=preview)

    async def mark_attended(self, appt: Appointment) -> None:
        """Поставить «пришла». НЕ передавать/изменять комментарий текущей записи."""
        return await super().mark_attended(appt)

    async def find_appointment(self, client: str, day, time: str) -> Appointment:
        """Найти запись клиента на дату и время. Если найдено 0 или несколько, бросить ошибку."""
        found = [a for a in await self.list_confirmed_appointments(day) if same_name(a.client_name, client) and a.dt.strftime("%H:%M") == time]
        if len(found) != 1:
            raise AltegioError("Найдена не одна запись клиента. Выберите нужную запись из списка за день.")
        return found[0]

    async def set_promo_prices(self, appt: Appointment, price: int) -> None:
        """Цену акционной услуги обнулить, добавить услугу «+предоплата» с ценой акции."""
        raise NotImplementedError

    async def pay_with_deposit(self, appt: Appointment, amount: int) -> None:
        """Списать amount с депозита клиента."""
        return await super().pay_with_deposit(appt, amount)

    async def pay_with_account(self, appt: Appointment, method: str, amount: int) -> None:
        """Оплата кассой: method = cash (Наличные) или transfer (Каспи перевод / QR)."""
        return await super().pay_with_account(appt, method, amount)

    async def pay_with_membership(self, appt: Appointment) -> str:
        """Найти активный абонемент клиента, списать визит. Вернуть остаток, например '2/7'."""
        return await super().pay_with_membership(appt)

    async def create_certificate(self, client_id: int, amount: int, method: str) -> None:
        """Оформить и оплатить сертификат на сумму залога указанным способом.

        Эта сумма НЕ должна повторно попадать в оплату услуг текущей записи.
        """
        raise NotImplementedError

    async def is_master_free(self, team_member_id: int, service: str | None, dt) -> bool:
        """Проверить услугу, полную длительность, рабочее окно и занятость; ошибка API — исключение."""
        return await super().is_master_free(team_member_id, service, dt)

    async def choose_next_master(self, appt: Appointment, service: str | None, dt) -> Prepared:
        """Приоритет следующего визита. Только чтение, создание пока не подключено."""
        masters = await self.working_masters(dt.date())
        candidates = sorted(masters, key=lambda key: (key != appt.team_member_id, key))
        for key in candidates:
            available = await self.is_master_free(key, service, dt)
            if type(available) is not bool:
                raise AltegioError("Не удалось проверить свободное время мастера.")
            if available:
                return Prepared(key, service, dt)
        if candidates:
            # Owner 11.12: never «Лист ожидания» while a master is on the schedule; book that master over the busy slot.
            linked = [key for key in candidates if all(key in s["staff"] for s in getattr(self, "_next_services", []))]
            if not linked:
                raise AltegioError("Мастер по расписанию не привязан к услуге следующей записи. Запись не создаю.")
            return Prepared(linked[0], service, dt, overbook=True)
        waiting = [key for key, name in (await self.team_members()).items() if self.is_waiting_list(name)]
        if len(waiting) != 1:
            raise AltegioError("В филиале не найден однозначный сотрудник «Лист ожидания».")
        return Prepared(waiting[0], service, dt, uses_waiting_list=True)

    async def create_appointment(self, appt: Appointment, team_member_id: int, service: str | None,
                                 dt, comment: str, status: str = "waiting") -> None:
        """Создать запись. service=None значит та же услуга, что в appt."""
        return await super().create_appointment(appt, team_member_id, service, dt, comment, status)
