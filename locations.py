"""Каталог филиалов для выбора. ID и названия сверены с подключённым Altegio."""
import json
import re
from pathlib import Path


def load_locations():
    rows = json.loads(Path(__file__).with_name("locations.json").read_text(encoding="utf-8"))
    result = {}
    for row in rows:
        location_id, title = row["id"], row["title"]
        if type(location_id) is not int or location_id <= 0 or not isinstance(title, str) or not title.strip() or location_id in result:
            raise ValueError("Некорректный каталог филиалов.")
        result[location_id] = title.strip()
    if not result:
        raise ValueError("Каталог филиалов пуст.")
    return result


LOCATIONS = load_locations()


def short_title(location_id):
    return re.sub(r"^Lalaser(?:\s+Land)?\s+", "", LOCATIONS[location_id], flags=re.IGNORECASE)


LOCATION_IDS = sorted(LOCATIONS, key=lambda key: short_title(key).casefold())
# Единый список: прокрутка Telegram не требует запросов «Далее/Назад».
PAGE_SIZE = len(LOCATION_IDS)
PAGE_COUNT = 1
