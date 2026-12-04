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


def retryable(exc):
    module = type(exc).__module__.split(".")[0]
    if module != "openai":
        return False
    if type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}:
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
    if code in {"insufficient_quota", "organization_usage_limit_exceeded", "organization_spend_limit_exceeded", "project_spend_limit_exceeded"}:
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
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.blocked_until = {}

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
                self.blocked_until[name] = self.clock() + delay
                logging.warning("Report AI unavailable: provider=%s status=%s cooldown_seconds=%s", name,
                                getattr(exc, "status_code", None), int(delay))
                continue
            self.blocked_until.pop(name, None)
            logging.info("Report parsed by %s", name)
            return result
        reserve = any(name == "openai_backup" for name, _ in providers)
        message = ("ИИ временно недоступны из-за лимита или ошибки связи. Попробуйте позже." if reserve else
                   "OpenAI временно недоступен из-за лимита или ошибки связи. Второй ключ OpenAI ещё не подключён.")
        waits=[self.blocked_until.get(name,0)-self.clock() for name,_ in providers]
        raise AIUnavailable(message,retry_after=min((wait for wait in waits if wait>0),default=60))
