"""Свободное перечисление зон не является названием товара из каталога."""
import re

BODY_WORDS = frozenset('ноги нога руки рука подмышки подмышек бикини голени голень бедра бедро предплечья предплечье лицо спина живот грудь ареолы губа подбородок пальцы рук ног тело шея ягодицы поясница'.split())
MODIFIERS = frozenset('полностью до локтя и плюс зона глубокое классическое верхняя белая линия все'.split())


def is_zone_description(value):
    value = value.casefold().replace('ё', 'е')
    if re.search(r'\d', value):
        return False
    words = set(re.findall(r'[а-яa-z]+', value))
    return bool(words & BODY_WORDS) and words <= BODY_WORDS | MODIFIERS
