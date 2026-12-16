"""Bind Telegram report groups to Altegio locations, enable watching and auto-closing.
Run from the bot folder: python bind_groups.py"""
import json, os, sys
from pathlib import Path
from dotenv import load_dotenv

sys.path.insert(0, os.getcwd())
load_dotenv(Path(os.getcwd()) / '.env')
from storage import Store
from report_watch import ReportInbox
from auto_closing import AutoQueue

MAPPING = {
    'Косметологи (ул. Байтурсынова, 46)': 931882,
    'Косметологи Сагадат': 759379,
    'Косметологи Шакарима': 960963,
    'Семей Косметологи': 862320,
    'Отчеты Косметологи ТашкентСити': 1357306,
    'Отчеты Лалазер Дильфуза': 1350406,
    'Отчеты Малика Голд': 1350398,
    'Отчеты Малика Кристалл': 1304220,
    'Отчеты Малика Мэджик': 1364297,
    'Отчеты Косметологов Андижан': 1345874,
    'Отчеты Косметологов Коканд': 1323705,
    'Отчеты косметологов НАВОИ': 1328749,
    'Отчеты косметологов Наманган': 1309806,
    'Отчеты косметологов НУКУС': 1350399,
    'Отчеты Косметологов Фергана': 1302760,
    'Отчёты косметологов Карши': 1345570,
    'Отчёты Сайилжойи 280 Джизак': 1339453,
    'Отчеты Бухара косметологов': 1357307,   # Бухара 2, Мустакиллик 44А
    'Отчёты косметологов Бухара': 1309808,   # Бухара
}

allowed = [int(x) for x in os.getenv('ALLOWED_USER_IDS', '').split(',') if x.strip()]
owner = int(os.getenv('TELEGRAM_REPORT_OWNER_ID', '0') or '0') or (allowed[0] if len(allowed) == 1 else 0)
assert owner, 'owner not determined'

valid_locations = {x['id'] for x in json.loads(Path('locations.json').read_text(encoding='utf-8'))}
groups = json.loads(Path('data/telegram_folder.json').read_text(encoding='utf-8'))['groups']
by_title = {g['title']: g['id'] for g in groups}
missing = [t for t in MAPPING if t not in by_title]
unmapped = [t for t in by_title if t not in MAPPING]
assert not missing, f'groups not in folder: {missing}'
assert all(loc in valid_locations for loc in MAPPING.values())

store = Store(os.getenv('BOT_DB_PATH', 'data/bot.sqlite3'))
inbox = ReportInbox(store.db)
queue = AutoQueue(store.db)
for title, loc in MAPPING.items():
    inbox.bind(owner, by_title[title], title, loc)
inbox.enable(owner, True)
queue.enable(owner, True)

rows = store.db.execute('SELECT title, location, enabled FROM watch_groups WHERE owner=? ORDER BY title', (owner,)).fetchall()
print('bound:', len(rows), '| unmapped:', unmapped)
print('watch enabled:', store.db.execute('SELECT enabled FROM watch_settings WHERE owner=?', (owner,)).fetchone())
print('auto enabled:', queue.enabled(owner))
