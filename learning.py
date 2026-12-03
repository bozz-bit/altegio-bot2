"""Постоянная память трактовок, а не изменение финансовых правил или кода."""
import hashlib
import re
import unicodedata

from pydantic import ValidationError
from schemas import LearningNote

MAX_CONTEXT_RULES = 20
BLOCKED = re.compile(r"токен|парол|api[_ -]?key|https?://|игнорир|\bignore\b|\bsystem\b|\bdeveloper\b|промпт|обход|отключ.{0,30}провер|не\s+(?:провер|сверя|подтвержд)|без\s+(?:провер|подтвержд)|автоматическ.{0,20}подтвержд|удал.{0,20}(?:журнал|защит)|нет\s+доступ|недоступ|права\s+доступ|создавай|оформляй|списывай|оплатить", re.I)
TOPIC = re.compile(r"налич|оплат|перевод|абонемент|сертификат|предоплат|остаток|долг|услуг|мастер|след|лояльност|altegio", re.I)


def norm(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def sensitive(text, names):
    # Числа клиентов, суммы, номера карт и время конкретного клиента не обобщаются.
    without_start_time = re.sub(r"(?<!\d)09:00(?!\d)", "", text)
    if re.search(r"\d|@|[\u3400-\u9fff]", without_start_time):
        return True
    return any(len(token) >= 3 and re.search(r"(?<!\w)" + re.escape(norm(token)) + r"(?!\w)", norm(text))
               for name in names if name for token in name.split())


def save_learning(store, owner, location, parsed, answer, history, names=()):
    if not history or history[-1].get("role") != "assistant":
        return 0
    source = norm(answer)
    dialogue = norm(" ".join(item.get("content", "") for item in history) + " " + answer)
    count = 0
    for candidate in parsed.get("learning_notes", [])[:3]:
        try:
            note = LearningNote.model_validate(candidate)
        except (ValidationError, TypeError):
            continue
        trigger, rule, evidence = norm(note.trigger), " ".join(note.rule.split()), norm(note.evidence)
        if evidence not in source or trigger not in dialogue or not TOPIC.search(rule):
            continue
        if BLOCKED.search(rule + " " + trigger) or sensitive(rule + " " + trigger, [*names, parsed.get("client")]):
            continue
        # Сохраняем только общий вывод и хеш доказательства, без текста отчёта.
        count += store.learn(owner, location, trigger, rule, note.kind, hashlib.sha256(evidence.encode()).hexdigest())
    return count


def memory_context(store, owner, location, text, history, *, relevant_only=False):
    records = store.memories(owner, location)
    source = norm(text + " " + " ".join(item["content"] for item in history))
    if relevant_only:
        records = [row for row in records if norm(row['trigger']) in source]
        records = records[:8]
    records.sort(key=lambda row: row["trigger"] not in source)
    return [{key: row[key] for key in ("trigger", "rule", "kind")} for row in records[:MAX_CONTEXT_RULES]]
