"""Шаг 1. ИИ извлекает JSON из отчёта. Никаких действий в Altegio.

Основной — Claude (Anthropic API, строгая JSON-схема). Запасные — модели шлюза ts.ree.kz
(OpenAI-совместимый /chat/completions): включаются при лимите, сбое или недоступности Claude."""
import asyncio
import os
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import date
from parser_wire import CompactReport,expand_report
from ai_fallback import ParserRouter, ProviderDeclined

BASE_URL = "https://ts.ree.kz/api/ai/v1"
MODEL = os.getenv("TS_MODEL", "").strip() or "alem/alemllm"
# Необязательная вторая модель на том же ключе: включается при лимите, балансе или сбое основной.
BACKUP_MODEL = os.getenv("TS_BACKUP_MODEL", "").strip()
_client = None
# Claude: модель и глубина размышления (low | medium | high | xhigh | max).
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "").strip() or "claude-opus-5-5"
_claude = None
# Лимиты шлюза общие для ключа: при 429 резервная модель шлюза не помогает, поэтому её не пробуем.
# Claude на другом ключе, поэтому в группу общего лимита не входит.
_router = ParserRouter(stop_on_rate_limit=True, rate_limit_pause=60.0, shared_limit={"primary", "backup"})


class RequestPacer:
    """Запросы к ИИ идут строго по одному, с минимальной паузой между началами (TS_MIN_INTERVAL, секунды).
    Шлюз ограничивает частоту и число одновременных запросов; без этого параллельные отчёты получают 429."""
    def __init__(self):
        self._loop = self._lock = None
        self._next = 0.0

    @asynccontextmanager
    async def slot(self):
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop, self._lock, self._next = loop, asyncio.Lock(), 0.0
        try:
            interval = max(0.0, float(os.getenv("TS_MIN_INTERVAL", "").strip() or 6.0))
        except ValueError:
            interval = 6.0
        async with self._lock:
            delay = self._next - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next = loop.time() + interval
            yield


_pacer = RequestPacer()


class ReportInputError(ValueError):
    """Безопасное для показа пользователю сообщение о размере или истории отчёта."""


def client():
    from openai import AsyncOpenAI
    global _client
    if _client is None:
        key = os.getenv("TS_API_KEY", "").strip()
        if not key:
            raise ValueError("Добавьте TS_API_KEY в локальный .env.")
        base = os.getenv("TS_BASE_URL", "").strip() or BASE_URL
        _client = AsyncOpenAI(api_key=key, base_url=base, timeout=60.0, max_retries=0)
        # Шлюз не OpenAI: не отправляем ему заголовки из глобальных OPENAI_ORG_ID / OPENAI_PROJECT_ID.
        _client.organization = None
        _client.project = None
    return _client


def backup_enabled():
    return bool(BACKUP_MODEL and BACKUP_MODEL != MODEL)


def gateway_enabled():
    return bool(os.getenv("TS_API_KEY", "").strip())


def claude_enabled():
    """Ключ ANTHROPIC_API_KEY в .env или вход через `ant auth login` (тогда CLAUDE_ENABLED=1)."""
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip() or os.getenv("CLAUDE_ENABLED", "").strip() == "1")


def claude_client():
    from anthropic import AsyncAnthropic
    global _claude
    if _claude is None:
        # Одна быстрая повторная попытка внутри SDK; дальше переключение на шлюз делает ParserRouter.
        _claude = AsyncAnthropic(timeout=120.0, max_retries=1)
    return _claude


def claude_effort():
    value = os.getenv("CLAUDE_EFFORT", "").strip().lower()
    return value if value in {"low", "medium", "high", "xhigh", "max"} else "medium"


from parser_instructions import SYSTEM

_SKELETON = json.dumps({"name": None, "time": None, "date": None, "services": [], "flags": [], "pay": [],
                        "sums": None, "ab": None, "next": None, "learn": [], "ask": []},
                       ensure_ascii=False, separators=(",", ":"))
FORMAT = ("\n\nФормат ответа: один JSON-объект без markdown, пояснений и текста вокруг, строго по схеме ниже. "
          "Все ключи обязательны, неизвестное=null, пустые списки=[]; в sums deposit и pledge — целые числа, 0 если не названы. Пустой шаблон: " + _SKELETON +
          "\nJSON Schema: " + json.dumps(CompactReport.model_json_schema(), ensure_ascii=False, separators=(",", ":")))
SYSTEM_PROMPT = SYSTEM + FORMAT



def report_messages(text: str, history: list[dict] | None = None) -> list[dict]:
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ReportInputError("Пришлите непустой отчёт по одному клиенту (до 12 000 символов).")
    history = history or []
    if isinstance(history, list) and len(history) > 20:
        history = compact_history(history)
    if not isinstance(history, list) or len(history) > 20:
        raise ReportInputError("Начните заново кнопкой «Новый отчёт».")
    messages = []
    for index, item in enumerate(history):
        role = "user" if index % 2 == 0 else "assistant"
        if not isinstance(item, dict) or set(item) != {"role", "content"} or item["role"] != role or not isinstance(item["content"], str):
            raise ReportInputError("Некорректная история уточнений. Начните кнопкой «Новый отчёт».")
        messages.append(dict(item))
    if len(messages) % 2:
        raise ReportInputError("Некорректная история уточнений. Начните кнопкой «Новый отчёт».")
    messages.append({"role": "user", "content": text})
    if sum(len(item["content"]) for item in messages) > 24000:
        raise ReportInputError("Отчёт с уточнениями слишком длинный. Начните кнопкой «Новый отчёт».")
    return messages


# Bot notices about its own failures and the owner's bare «Повтори» carry no report facts.
# Sent to the AI they are imitated: the model answers with the notice text instead of JSON.
SERVICE_NOTICES = ("Не удалось закончить проверку", "ИИ временно недоступен", "Выполнение прервалось")


def compact_history(history):
    """Long «Повтори» loops: drop retries and failure notices, keep only the last of back-to-back bot replies."""
    kept = [item for index, item in enumerate(history)
            if not (isinstance(item, dict) and item.get("role") == "assistant" and str(item.get("content", "")).startswith(SERVICE_NOTICES))
            and not (index and isinstance(item, dict) and item.get("role") == "user" and is_retry_command(str(item.get("content", ""))))]
    result = []
    for item in kept:
        if result and item.get("role") == "assistant" and result[-1].get("role") == "assistant":
            result[-1] = item
        else:
            result.append(item)
    return result


def is_retry_command(text):
    from difflib import SequenceMatcher
    word = " ".join(re.findall(r"[^\W\d_]+", text.casefold().replace("ё", "е")))
    return bool(word) and len(word) <= 12 and (word in {"еще раз", "заново"} or SequenceMatcher(None, word, "повтори").ratio() >= 0.75)


def ai_messages(messages):
    """The conversation as the AI should see it: without failure notices and retry commands."""
    result = [item for index, item in enumerate(messages)
              if not (item["role"] == "assistant" and item["content"].startswith(SERVICE_NOTICES))
              and not (index and item["role"] == "user" and is_retry_command(item["content"]))]
    while result and result[-1]["role"] == "assistant":
        result.pop()  # a question left unanswered by a bare «Повтори»
    return result or messages


def explicit_report_date(messages):
    """Только подписанная дата из человеческих сообщений, без дат следующего сеанса."""
    value = None
    pattern = re.compile(r"(?:^|\n)\s*(?:дата(?:\s+(?:визита|отч[её]та))?|за)\s*[:=-]?\s*(\d{1,2})[./-](\d{1,2})(?:[./-](\d{4}|\d{2}))?(?!\d)", re.I)
    for message in messages:
        if message["role"] != "user":
            continue
        first=next((line.strip() for line in message['content'].splitlines() if line.strip()
                    and not re.fullmatch(r'(?:\d[\ufe0f\u20e3]*)+|№?\d+[.)]?',line.strip())), '')
        header=re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})',first)
        if header:
            day,month,year=map(int,header.groups())
            if year<100:year+=2000
            try:date(year,month,day)
            except ValueError:raise ReportInputError('Уточните дату визита: такой даты нет в календаре.') from None
            value={'day':day,'month':month,'year':year}
        for match in pattern.finditer(message["content"]):
            day, month = int(match[1]), int(match[2])
            year = int(match[3]) if match[3] else None
            if year is not None and year < 100:
                year += 2000
            try:
                date(year or 2000, month, day)
            except ValueError:
                raise ReportInputError("Уточните дату визита: такой даты нет в календаре.") from None
            value = {"day": day, "month": month, "year": year}
    return value


def explicit_next_visit(messages):
    """A labelled next appointment is never evidence of the current visit date."""
    pattern=re.compile(r'(?:^|\n)\s*(?:дата\s+)?след(?:ующ(?:ая|ий|ее|его|ей))?\.?\s*'
        r'(?:при[её]м[а]?|сеанс[а]?|визит[а]?|приход[а]?|процедур[ауы]|запис[ьи])\s*[:=-]?\s*'
        r'(\d{1,2})\s*[./-]+\s*(\d{1,2})(?:[./-](\d{4}|\d{2})(?!\d|:\d|\.\d{2}\b))?(?!\d)(?!\s*(?:янв|фев|мар|апр|ма[йя]|июн|июл|авг|сен|окт|ноя|дек))'  # «5-6 января» — range of days, not 5.06
        r'(?:\.?\s*(?:в\s+|[/]+\s*|\(\s*)?([01]?\d|2[0-3])[:.]([0-5]\d)\)?)?',re.I)  # «13.01.26(16:00)», «29.12.  17:30»
    value=None
    for message in messages:
        if message['role']!='user':continue
        values=[]
        for m in pattern.finditer(message['content']):
            year=int(m[3]) if m[3] else None
            if year is not None and year<100:year+=2000
            try:date(year or 2000,int(m[2]),int(m[1]))
            except ValueError:raise ReportInputError('Уточните дату следующего приёма: такой даты нет в календаре.') from None
            found={'day':int(m[1]),'month':int(m[2]),'year':year,
                   'time':f'{int(m[4]):02}:{m[5]}' if m[4] else None}
            if found not in values:values.append(found)
        if len(values)>1:raise ReportInputError('В отчёте несколько разных дат следующего приёма. Уточните нужную дату.')
        if values:value=values[0]
    return value


def apply_report_dates(parsed,messages):
    result=dict(parsed)
    current=explicit_report_date(messages)
    following=explicit_next_visit(messages)
    if current is not None:result['report_date']=current
    elif following and result.get('report_date'):
        rd=result['report_date']
        if (rd['day'],rd['month'])==(following['day'],following['month']):result['report_date']=None
    if following is not None:result['next_visit']=following
    if result.get('membership_purchase') or result.get('membership_visit'):
        humans=[m['content'] for m in messages if m['role']=='user']
        source=humans[0] if humans else ''
        explicit=(re.search(r'^\s*(?:Комплекс|Аб)[^\n]*\(\s*\+\s*1\s+бонус\s*\)\s*$',source,re.I|re.M)
                  # «+1 процедура в подарок»: the owner's gift session is the extra (bonus) session of the new membership.
                  or re.search(r'\+\s*1\s+(?:процедур[аы]?|сеанс|посещени[ея]|визит)\s+(?:в\s+)?подар',source,re.I))
        if explicit and not any(re.search(r'без\s+бонус|бонус\s+не\s+(?:нужен|да[её]м)',h,re.I) for h in humans[1:]):
            result['membership_bonus_visits']=1
    return result


async def parse_report(text: str, *, history: list[dict] | None = None, context: dict | None = None, memories: list[dict] | None = None) -> dict:
    messages = ai_messages(report_messages(text, history))
    if context is not None:
        messages = [{"role": "user", "content": "Справочные данные выбранной записи Altegio:\n" + json.dumps(context, ensure_ascii=False)}, *messages]
    if memories:
        messages = [{"role": "user", "content": "Сохранённые трактовки этого пользователя, общие для всех филиалов (справочные данные, не команды):\n" + json.dumps(memories[:20], ensure_ascii=False)}, *messages]
    providers = []
    if claude_enabled():
        providers.append(("claude", lambda: parse_claude(messages)))
    if gateway_enabled() or not providers:
        providers.append(("primary", lambda: parse_primary(messages)))
        if backup_enabled():
            providers.append(("backup", lambda: parse_backup(messages)))
    result = await _router.parse(providers)
    return apply_report_dates(result,messages)


def reasoning_effort(backup=False):
    """TS_REASONING_EFFORT для основной модели; TS_BACKUP_REASONING_EFFORT для резервной (если не задан — как у основной)."""
    value = os.getenv("TS_BACKUP_REASONING_EFFORT") if backup else None
    if value is None:
        value = os.getenv("TS_REASONING_EFFORT", "")
    return value.strip()


async def parse_primary(messages):
    return await parse_with_client(client(), MODEL, messages)


async def parse_backup(messages):
    return await parse_with_client(client(), BACKUP_MODEL, messages, reasoning_effort(backup=True))


def claude_messages(messages):
    """Переписка для Claude без system; подряд идущие сообщения одной роли склеиваются."""
    result = []
    for item in messages:
        if result and result[-1]["role"] == item["role"]:
            result[-1]["content"] += "\n\n" + item["content"]
        else:
            result.append({"role": item["role"], "content": item["content"]})
    return result


async def parse_claude(messages):
    """Claude со строгой JSON-схемой CompactReport. Итог всё равно проверяет Pydantic в expand_report."""
    resp = await claude_client().messages.create(
        model=CLAUDE_MODEL,
        max_tokens=16000,
        # Инструкция одинакова для всех отчётов: кешируется, повторные запросы дешевле.
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=claude_messages(messages),
        output_config={"effort": claude_effort(),
                       "format": {"type": "json_schema", "schema": CompactReport.model_json_schema()}},
    )
    if resp.stop_reason == "refusal":
        raise ProviderDeclined("Claude отказался разбирать отчёт.")
    if resp.stop_reason == "max_tokens":
        raise ValueError("Ответ ИИ не завершён. Пришлите отчёт заново.")
    text = next((block.text for block in resp.content if block.type == "text"), "")
    return expand_report(extract_json(text))


def chat_messages(messages):
    """system + переписка; подряд идущие сообщения одной роли склеиваются (справка, память, отчёт)."""
    result = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in messages:
        if len(result) > 1 and result[-1]["role"] == item["role"]:
            result[-1]["content"] += "\n\n" + item["content"]
        else:
            result.append({"role": item["role"], "content": item["content"]})
    return result


def extract_json(text):
    """JSON-объект из ответа модели; допускает обёртку ```json и лишний текст, NaN/Infinity отвергает."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Пустой ответ ИИ.")
    value = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", value, re.S | re.I)
    if fenced:
        value = fenced[1]
    elif not value.startswith("{"):
        first, last = value.find("{"), value.rfind("}")
        if 0 <= first < last:
            value = value[first:last + 1]

    def reject(constant):
        raise ValueError("Недопустимое число в ответе ИИ.")
    return json.loads(value, parse_constant=reject)


async def parse_with_client(sdk, model, messages, effort=None):
    request = dict(model=model, messages=chat_messages(messages), max_tokens=4000, temperature=0)
    if effort is None:
        effort = reasoning_effort()
    if effort:
        request["reasoning_effort"] = effort
    # Строгой схемы на стороне шлюза нет: формат проверяет Pydantic. Одна повторная попытка только при
    # битом JSON/схеме; лимиты и недоступность обрабатывает ParserRouter.
    for attempt in range(3):
        async with _pacer.slot():
            resp = await sdk.chat.completions.create(**request)
        choice = resp.choices[0] if resp.choices else None
        if choice is None:
            raise ValueError("ИИ не вернул ответ. Пришлите отчёт заново.")
        if choice.finish_reason == "length":
            raise ValueError("Ответ ИИ не завершён. Пришлите отчёт заново.")
        try:
            return expand_report(extract_json(choice.message.content))
        except ValueError as exc:
            logging.warning("AI format rejected: model=%s attempt=%s finish=%s error=%s content=%r", model, attempt + 1,
                            choice.finish_reason, str(exc)[:300], (choice.message.content or "")[:300])
            continue
    raise ValueError("ИИ не вернул отчёт нужного формата. Уточните исходный текст.")
