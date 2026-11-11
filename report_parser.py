"""Шаг 1. Claude превращает свободный текст отчёта в JSON. Больше он ничего не делает."""
import json
import os
import re

from anthropic import AsyncAnthropic

MODEL = os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
_client = None


def client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic()  # ключ берётся из ANTHROPIC_API_KEY
    return _client


SYSTEM = """Ты разбираешь отчёты косметологов клиники и возвращаешь ТОЛЬКО JSON, без пояснений и без ```.

Схема:
{
 "client": "имя клиента",
 "time": "HH:MM время визита",
 "report_date": {"day": int, "month": int} или null (если дата визита в отчёте не указана),
 "main_services": [{"name": str, "price": int}],   // услуги, оказанные в визите; [] если оплата только по абонементу
 "promo": bool,                  // клиент пришёл по акции (строка "По акции N")
 "deposit_used": int,            // "Предоплата" = списание с депозита клиента
 "payments": [{"method": "cash"|"transfer"|"membership", "amount": int}],
 "membership_visit": bool,       // визит оплачен списанием абонемента ("по абонементу")
 "pledge": int,                  // "Залог" = сумма, которую надо оформить сертификатом
 "next_service": str|null,       // услуга следующей записи; null = та же, что в этом визите
 "next_visit": {"day": int, "month": int, "time": "HH:MM"} или null,
 "total": int|null,              // "Общ" / "Итого"
 "questions": [str]              // всё, что непонятно. НИЧЕГО не выдумывай, спрашивай
}

Правила:
- Точка в числе разделяет тысячи: 686.000 = 686000, 1274.000 = 1274000.
- Способ оплаты: "наличные" = cash, "перевод"/"каспи"/"qr" = transfer, "по аб"/"по абонементу" = membership.
- "Залог: На ЛЭ": сумма залога стоит в следующей строке ("По аб ... 888.000"), это pledge, а не оплата абонементом.
- Строки вида "1/3" или "Аб №1(5)" в отчёте с залогом: первая цифра = номер комплекса.
  next_service = "ЛЭ Комплекс <цифра>". Количество сеансов игнорируй.
- Если способ оплаты денег не указан, добавь вопрос в questions.
- Если в отчёте несколько клиентов, верни вопрос, что отчёт должен быть про одного клиента.

Примеры.

Текст: Дурдона 16:00 / Отбеливание 1(1) 686.000 / Предоплата:300.000 / Перевод :386.000 / Залог : На ЛЭ / По аб 1(5) 888.000 / 1/3 / Общ : 1274.000 / След приход: 14//11 15:00
JSON: {"client":"Дурдона","time":"16:00","report_date":null,"main_services":[{"name":"Отбеливание","price":686000}],"promo":false,"deposit_used":300000,"payments":[{"method":"transfer","amount":386000}],"membership_visit":false,"pledge":888000,"next_service":"ЛЭ Комплекс 1","next_visit":{"day":14,"month":11,"time":"15:00"},"total":1274000,"questions":[]}

Текст: Ойгуль 12:00 / По акции 550.000 / Залог: 200.000 / Аб №1(5) / Итого: 750.000 / След приход: 26.11// 14:00 / наличные
JSON: {"client":"Ойгуль","time":"12:00","report_date":null,"main_services":[{"name":"Акция","price":550000}],"promo":true,"deposit_used":0,"payments":[{"method":"cash","amount":550000}],"membership_visit":false,"pledge":200000,"next_service":"ЛЭ Комплекс 1","next_visit":{"day":26,"month":11,"time":"14:00"},"total":750000,"questions":[]}

Текст: Сымбат 9:00 / По абонементу / 31 января 9:00
JSON: {"client":"Сымбат","time":"09:00","report_date":null,"main_services":[],"promo":false,"deposit_used":0,"payments":[],"membership_visit":true,"pledge":0,"next_service":null,"next_visit":{"day":31,"month":1,"time":"09:00"},"total":null,"questions":[]}
"""


async def parse_report(text: str) -> dict:
    resp = await client().messages.create(
        model=MODEL,
        max_tokens=1000,
        system=SYSTEM,
        messages=[{"role": "user", "content": text}],
    )
    raw = "".join(b.text for b in resp.content if b.type == "text")
    raw = re.sub(r"```json|```", "", raw).strip()
    return json.loads(raw)
