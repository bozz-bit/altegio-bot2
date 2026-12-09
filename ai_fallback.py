"""Переключение только чтения отчётов между ИИ. Не вызывает Altegio."""
import logging
import math
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


class AIUnavailable(RuntimeError):
    """Сообщение без ключей, текста отчёта и сырых ответов провайдеров."""
    def __init__(self,message,retry_after=60):
        super().__init__(message)
        self.retry_after=max(1,min(86400,float(retry_after)))


class ProviderDeclined(RuntimeError):
    """Модель отказалась отвечать (refusal): пробуем следующий ИИ, без долгой паузы."""


# Коды шлюза ts.ree.kz: монеты/бюджет кончились или модель закрыта. Пока это не исправят,
# повтор бесполезен, но другая модель того же шлюза может ответить.
LONG_PAUSE_CODES = {"insufficient_quota", "organization_usage_limit_exceeded", "organization_spend_limit_exceeded",
                    "project_spend_limit_exceeded", "insufficient_balance", "budget_exhausted", "model_not_allowed",
                    "disabled"}


# Claude: при этих ответах переключаемся на запасной ИИ и долго не повторяем
# (неверный ключ, нет доступа к модели, кончились кредиты).
CLAUDE_LONG_PAUSE_STATUSES = {401, 403, 404}


def claude_billing(exc):
    return (type(exc).__module__.split(".")[0] == "anthropic" and getattr(exc, "status_code", None) in (400, 402)
            and "credit balance" in str(getattr(exc, "message", "")).lower())


def retryable(exc):
    module = type(exc).__module__.split(".")[0]
    if module == "anthropic":
        if type(exc).__name__ in {"APIConnectionError", "APITimeoutError"} or claude_billing(exc):
            return True
        status = getattr(exc, "status_code", None)
        return status in (408, 429) or status in CLAUDE_LONG_PAUSE_STATUSES or isinstance(status, int) and 500 <= status <= 599
    if isinstance(exc, ProviderDeclined):
        return True
    if module != "openai":
        return False
    if type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}:
        return True
    if getattr(exc, "code", None) in LONG_PAUSE_CODES:
        return True
    status = getattr(exc, "status_code", None)
    return status in (408, 429) or isinstance(status, int) and 500 <= status <= 599


def seconds(value):
    try:
        result = float(value)
    except (ValueError, TypeError):
        parts = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?", str(value))
        if not parts or not any(parts.groups()):
            return None
        result = sum(float(part or 0) * scale for part, scale in zip(parts.groups(), (3600, 60, 1, .001)))
    return result if math.isfinite(result) and result > 0 else None


def cooldown(exc):
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    code = getattr(exc, "code", None) or (error.get("code") if isinstance(error, dict) else None)
    if code in LONG_PAUSE_CODES or claude_billing(exc):
        return 1800.0
    if isinstance(exc, ProviderDeclined):
        return 1.0
    if type(exc).__module__.split(".")[0] == "anthropic" and getattr(exc, "status_code", None) in CLAUDE_LONG_PAUSE_STATUSES:
        return 1800.0
    headers = getattr(getattr(exc, "response", None), "headers", {})
    delay = seconds(headers.get("retry-after"))
    if delay is None and headers.get("retry-after"):
        try:
            delay = (parsedate_to_datetime(headers["retry-after"]) - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            pass
    if delay is None:
        milliseconds = seconds(headers.get("retry-after-ms"))
        delay = milliseconds / 1000 if milliseconds else None
    if delay is None and isinstance(error,dict):
        retry_hint=re.search(r'Please try again in\s+((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)',str(error.get('message','')),re.I)
        if retry_hint:delay=seconds(retry_hint[1].lower())
    if delay is None and getattr(exc, "status_code", None) == 429:
        exhausted,unknown,available_resets=[],[],[]
        for dimension in ('requests','tokens','project-tokens'):
            reset=seconds(headers.get('x-ratelimit-reset-'+dimension))
            if reset is None:continue
            available_resets.append(reset)
            try:remaining=float(headers['x-ratelimit-remaining-'+dimension])
            except (KeyError,TypeError,ValueError):remaining=None
            if remaining is None or not math.isfinite(remaining):unknown.append(reset)
            elif remaining<=0:exhausted.append(reset)
        # A full bucket refill is not a mandatory pause while tokens/requests remain.
        delay=max(exhausted) if exhausted else (unknown[0] if len(available_resets)==len(unknown)==1 else 60.0)
    return min(86400.0, max(1.0, delay if delay is not None else 30.0))


class ParserRouter:
    def __init__(self, clock=time.monotonic, stop_on_rate_limit=False, rate_limit_pause=0.0, shared_limit=None):
        self.clock = clock
        self.blocked_until = {}
        # После 429 запросы прекращаются минимум на rate_limit_pause секунд (дальше вдвое, до 5 минут):
        # отклонённые запросы тоже считаются шлюзом, частые повторы не дают окну лимита освободиться.
        self.rate_limit_pause = rate_limit_pause
        self.rate_hits = 0
        # Все провайдеры на одном ключе делят лимит частоты: при обычном 429 запасной ИИ не пробуем.
        self.stop_on_rate_limit = stop_on_rate_limit
        # Имена провайдеров на общем ключе (None — все). ИИ вне группы (Claude) при 429 шлюза всё равно пробуется.
        self.shared_limit = shared_limit

    async def parse(self, providers):
        """Один вызов каждого доступного ИИ; ошибки данных и отказ не обходятся."""
        for name, parse in providers:
            if self.blocked_until.get(name, 0) > self.clock():
                continue
            try:
                result = await parse()
            except Exception as exc:
                if not retryable(exc):
                    raise
                delay = cooldown(exc)
                group = [other for other, _ in providers if self.shared_limit is None or other in self.shared_limit]
                plain_rate_limit = (self.stop_on_rate_limit and name in group and getattr(exc, "status_code", None) == 429
                                    and getattr(exc, "code", None) not in LONG_PAUSE_CODES)
                if plain_rate_limit and self.rate_limit_pause:
                    self.rate_hits += 1
                    delay = max(delay, min(300.0, self.rate_limit_pause * 2 ** (self.rate_hits - 1)))
                self.blocked_until[name] = self.clock() + delay
                logging.warning("Report AI unavailable: provider=%s status=%s code=%s cooldown_seconds=%s gateway_message=%s",
                                name, getattr(exc, "status_code", None), getattr(exc, "code", None), int(delay),
                                str(getattr(exc, "message", ""))[:160])
                if plain_rate_limit:
                    for other in group:
                        self.blocked_until[other] = max(self.blocked_until.get(other, 0), self.clock() + delay)
                continue
            self.blocked_until.pop(name, None)
            if self.shared_limit is None or name in self.shared_limit:
                self.rate_hits = 0
            logging.info("Report parsed by %s", name)
            return result
        message = "ИИ временно недоступен: лимит запросов, баланс монет или ошибка связи. Попробуйте позже."
        waits=[self.blocked_until.get(name,0)-self.clock() for name,_ in providers]
        raise AIUnavailable(message,retry_after=min((wait for wait in waits if wait>0),default=60))
