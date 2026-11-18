"""Шаг 3. Обёртка над Altegio API. Здесь заглушки: их заполняем по документации Altegio.

Авторизация (из документации): заголовки
  Authorization: Bearer <partner_token>, User <user_token>
  Accept: application/vnd.api.v2+json
Базовый адрес: https://api.alteg.io/api/v1
"""
import os
from dataclasses import dataclass


BASE = "https://api.alteg.io/api/v1"
LOCATION_ID = int(os.getenv("ALTEGIO_LOCATION_ID", "785553"))
WAITING_LIST_ID = os.getenv("WAITING_LIST_TEAM_MEMBER_ID")


@dataclass
class Appointment:
    id: int
    client_id: int
    client_name: str
    phone: str
    team_member_id: int
    service_id: int
    service_title: str


@dataclass
class Prepared:
    """Результат read-only проверок перед первым изменением."""
    team_member_id: int
    service: str | None
    dt: object
    uses_waiting_list: bool = False


class Altegio:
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
        async with aiohttp.ClientSession(headers=self.headers) as s:
            async with s.request(method, f"{BASE}{path}", **kw) as r:
                data = await r.json()
                if r.status >= 400:
                    raise RuntimeError(f"Altegio {r.status}: {data}")
                return data

    # ---- методы, которые нужно реализовать ----
    async def prepare_execution(self, appt: Appointment, plan) -> Prepared:
        """Только чтение, НИКАКИХ изменений.

        До любых списаний проверить принадлежность записи филиалу/клиенту, её статус,
        актуальную цену услуг, достаточный депозит, однозначный активный абонемент
        и доступный визит. Для set_promo подтвердить первый визит по акции.
        Разрешить точные ID услуг, касс, сертификата и сотрудника «Лист ожидания».
        Даты плана заданы в BUSINESS_TIMEZONE; преобразовать в формат API явно.
        Выбрать того же мастера при свободном окне полной длительности, иначе
        «Лист ожидания»; проверить возможность создания записи и вернуть Prepared.
        Если нужны уточнения или возможности API не хватает — ошибка до записи.
        При реализации операций использовать подготовленные и проверенные ID.
        """
        raise NotImplementedError("Altegio API ещё не подключён: изменения запрещены.")

    async def mark_attended(self, appt: Appointment) -> None:
        """Поставить «пришла». НЕ передавать/изменять комментарий текущей записи."""
        raise NotImplementedError

    async def find_appointment(self, client: str, day, time: str) -> Appointment:
        """Найти запись клиента на дату и время. Если найдено 0 или несколько, бросить ошибку."""
        raise NotImplementedError

    async def set_promo_prices(self, appt: Appointment, price: int) -> None:
        """Цену акционной услуги обнулить, добавить услугу «+предоплата» с ценой акции."""
        raise NotImplementedError

    async def pay_with_deposit(self, appt: Appointment, amount: int) -> None:
        """Списать amount с депозита клиента."""
        raise NotImplementedError

    async def pay_with_account(self, appt: Appointment, method: str, amount: int) -> None:
        """Оплата кассой: method = cash (Наличные) или transfer (Каспи перевод / QR)."""
        raise NotImplementedError

    async def pay_with_membership(self, appt: Appointment) -> str:
        """Найти активный абонемент клиента, списать визит. Вернуть остаток, например '2/7'."""
        raise NotImplementedError

    async def create_certificate(self, client_id: int, amount: int, method: str) -> None:
        """Оформить и оплатить сертификат на сумму залога указанным способом.

        Эта сумма НЕ должна повторно попадать в оплату услуг текущей записи.
        """
        raise NotImplementedError

    async def is_master_free(self, team_member_id: int, service: str | None, dt) -> bool:
        """Свободен ли мастер на дату и время (поиск свободных окон)."""
        raise NotImplementedError

    async def create_appointment(self, appt: Appointment, team_member_id: int, service: str | None,
                                 dt, comment: str, status: str = "waiting") -> None:
        """Создать запись. service=None значит та же услуга, что в appt."""
        raise NotImplementedError
