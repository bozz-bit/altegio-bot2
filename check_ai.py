"""Проверка подключения ИИ (Claude и запасного шлюза) без Altegio и Telegram: python check_ai.py
Ключ на экран не выводится."""
import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()

import report_parser  # noqa: E402

SAMPLE = "Гуля 11:30\nПо аб N1 4/5\nПолностью оплачен\nСлед сеанс: 27.12\nДата визита: 21.11.2026"


async def show_raw(sdk, model, effort):
    """Что модель реально вернула на тестовый отчёт (только тестовые данные, без ключа)."""
    request = dict(model=model, messages=report_parser.chat_messages(report_parser.report_messages(SAMPLE)),
                   max_tokens=4000, temperature=0)
    if effort:
        request["reasoning_effort"] = effort
    try:
        resp = await sdk.chat.completions.create(**request)
    except Exception as exc:
        print("  (сырой ответ получить не удалось:", type(exc).__name__, ")")
        return
    choice = resp.choices[0]
    print("  --- сырой ответ модели ---")
    print("  finish_reason:", choice.finish_reason, "| usage:", resp.usage)
    print("  content:", repr((choice.message.content or "")[:1500]))
    extra = getattr(choice.message, "model_extra", None) or {}
    for name in ("reasoning_content", "reasoning"):
        if extra.get(name):
            print(f"  {name} (начало):", repr(str(extra[name])[:500]))
    print("  --- конец ---")


async def try_model(sdk, model, backup=False):
    import openai
    effort = report_parser.reasoning_effort(backup=backup)
    print(f"\nМодель {model} (reasoning_effort={effort or 'не задан'}):")
    try:
        result = await report_parser.parse_with_client(sdk, model, report_parser.report_messages(SAMPLE), effort)
    except openai.APIStatusError as exc:
        text = str(exc.message)
        if "<html" in text.lower() or "<!doctype" in text.lower():
            text = "сервер шлюза отвечает страницей «Идёт обновление» (идёт выкладка у школы, подождите 5–10 минут)"
        print(f"  ОШИБКА шлюза: HTTP {exc.status_code}, код {exc.code}: {text[:300]}")
        return False
    except openai.APIConnectionError:
        print("  ОШИБКА: нет связи со шлюзом (проверьте интернет и TS_BASE_URL).")
        return False
    except ValueError as exc:
        print(f"  Модель ответила, но не по формату: {exc}")
        await show_raw(sdk, model, effort)
        return False
    print("  OK, разобрано:")
    print("   клиент:", result["client"], "| время:", result["time"], "| абонемент:", result["membership_visit"],
          "| сеанс:", result["membership_session"], "из", result["membership_total_visits"])
    print("   долг:", result["debt"], "| след. визит:", result["next_visit"], "| вопросы:", result["questions"])
    print("   Ожидается: Гуля, 11:30, абонемент True, сеанс 4 из 5, долг 0, след. визит 27.12.")
    return True


async def check_claude():
    import anthropic
    print(f"\nClaude {report_parser.CLAUDE_MODEL} (effort={report_parser.claude_effort()}):")
    try:
        result = await report_parser.parse_claude(report_parser.report_messages(SAMPLE))
    except anthropic.AuthenticationError:
        print("  ОШИБКА: ключ не принят. Проверьте ANTHROPIC_API_KEY или выполните `ant auth login`.")
        return False
    except anthropic.APIStatusError as exc:
        print(f"  ОШИБКА Claude: HTTP {exc.status_code}: {str(exc.message)[:300]}")
        return False
    except anthropic.APIConnectionError:
        print("  ОШИБКА: нет связи с api.anthropic.com.")
        return False
    except Exception as exc:
        print(f"  Claude ответил, но не по формату или отказался: {type(exc).__name__}: {exc}")
        return False
    print("  OK, разобрано:")
    print("   клиент:", result["client"], "| время:", result["time"], "| абонемент:", result["membership_visit"],
          "| сеанс:", result["membership_session"], "из", result["membership_total_visits"])
    print("   долг:", result["debt"], "| след. визит:", result["next_visit"], "| вопросы:", result["questions"])
    print("   Ожидается: Гуля, 11:30, абонемент True, сеанс 4 из 5, долг 0, след. визит 27.12.")
    await report_parser.claude_client().close()
    return True


async def main():
    if not (report_parser.claude_enabled() or report_parser.gateway_enabled()):
        print("Нет ни ANTHROPIC_API_KEY, ни TS_API_KEY (или .env не найден). Запускайте скрипт из папки проекта, где лежит .env.")
        return 1
    claude_ok = await check_claude() if report_parser.claude_enabled() else None
    if claude_ok is None:
        print("Claude не подключён (нет ANTHROPIC_API_KEY и CLAUDE_ENABLED=1).")
    key = os.getenv("TS_API_KEY", "").strip()
    if not key:
        print("\nЗапасной шлюз ts.ree.kz не подключён (TS_API_KEY пуст).")
        print("\nИтог:", "всё работает." if claude_ok else "есть проблемы, см. выше.")
        return 0 if claude_ok else 1
    print(f"Ключ найден (длина {len(key)}, начинается с sk-ts-: {key.startswith('sk-ts-')}).")
    sdk = report_parser.client()
    try:
        listed = [m.id for m in (await sdk.models.list()).data]
        print("Доступные модели:", ", ".join(listed))
        for name in filter(None, (report_parser.MODEL, report_parser.BACKUP_MODEL)):
            if name not in listed:
                print(f"ВНИМАНИЕ: модели {name} нет в списке доступных.")
    except Exception as exc:  # список моделей необязателен для работы бота
        print("Список моделей получить не удалось:", type(exc).__name__)
    ok = await try_model(sdk, report_parser.MODEL)
    if report_parser.backup_enabled():
        ok = await try_model(sdk, report_parser.BACKUP_MODEL, backup=True) and ok
    await sdk.close()
    ok = ok and claude_ok is not False
    print("\nИтог:", "всё работает." if ok else "есть проблемы, см. выше.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
