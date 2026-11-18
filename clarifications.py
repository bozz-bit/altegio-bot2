"""Короткие уточнения для пользователя; полные проверки остаются в rules.py."""
import re

from rules import Plan

MAX_QUESTIONS = 3


def questions_for_user(plan: Plan) -> list[str]:
    result = []
    if not plan.client and not plan.time:
        result.append("Напишите имя клиента и время текущего визита, например: «Сымбат 09:00».")
    elif not plan.client:
        result.append("Как зовут клиента?")
    elif not plan.time:
        result.append("Во сколько был текущий визит?")
    seen = set()
    for question in result:
        seen.add(question.casefold().rstrip(".?! "))
    for question in plan.questions:
        question = " ".join(question.split())
        # Если данных нет, единый вопрос выше заменяет отдельные повторы модели и кода.
        if not plan.client and question == "Укажите имя клиента.":
            continue
        if not plan.time and question == "Укажите время текущего визита. Время следующей записи его не заменяет.":
            continue
        identity = re.search(r"имя|фио|зовут", question, re.I) if not plan.client else None
        current_time = re.search(r"время (?:текущего )?визита|во сколько", question, re.I) if not plan.time else None
        other_issue = re.search(r"\d|сумм|оплат|услуг|стоим|цен|абон|след|дат|мастер", question, re.I)
        if (identity or current_time) and not other_issue:
            continue
        key = question.casefold().rstrip(".?! ")
        if key not in seen:
            result.append(question)
            seen.add(key)
    return result[:MAX_QUESTIONS]
