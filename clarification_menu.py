"""Local inbox presentation: no AI or Altegio requests when browsing reports."""
import hashlib
import json
import re
from datetime import date

from aiogram.types import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from locations import LOCATIONS, short_title

PAGE_SIZE = 8
QUESTION_STATES = ('needs_answer', 'waiting')


def case_source(case):
    history = json.loads(case['history'])
    return history[0]['content'] if history else case['next_text']


def question_revision(case):
    return hashlib.sha256(json.dumps([case['history'], case['question']], ensure_ascii=False).encode()).hexdigest()


def client_label(case):
    """A display label only; execution always rebinds the report against Altegio."""
    lines = [line.strip() for line in case_source(case).splitlines() if line.strip()]
    def name_of(value):
        value=re.sub(r'^(?:[01]?\d|2[0-3])[:.][0-5]\d\s*','',value.strip())
        value=re.sub(r'\s*\([^)]*\)\s*$','',value)
        value=re.split(r'\bпо\s+(?:аб|акци)',value,maxsplit=1,flags=re.I)[0]
        value=re.split(r'[,;:\d]',value,maxsplit=1)[0].strip(' .-—')
        if re.match(r'^(?:по|визит|оплат|время|дата|след|абонемент|аб\b|долг|остаток|предоплат|мастер|зон|комплекс|вся|полност|бритва|комментар|налич|перевод|способ|итог)',value,re.I):return None
        return value if re.fullmatch(r'[^\W\d_]+(?:[- ][^\W\d_]+){0,2}',value,re.U) else None
    for line in lines:
        explicit=re.match(r'^(?:Имя(?:\s+клиента)?|Клиент)\b\s*[:.\-—]*\s*(.+)',line,re.I)
        if explicit and (name:=name_of(explicit[1])):return name
    for line in lines:
        if name:=name_of(line):return name
    return f'Отчёт №{case["id"]}'


def location_label(location):
    return short_title(location) if location in LOCATIONS else 'Архивный филиал'


def back_keyboard():
    return Markup(inline_keyboard=[[Button(text='📥 Входящие отчёты', callback_data='watch:inbox')],
                                   [Button(text='🏠 Главное меню', callback_data='nav:menu')]])


def pending_page(queue, owner, page=0, *, blocked=False):
    states = ('blocked',) if blocked else QUESTION_STATES
    placeholders = ','.join('?' for _ in states)
    where = f'owner=? AND chat=? AND state IN ({placeholders}) AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=auto_cases.owner AND i.location=auto_cases.location)'
    params = (owner, owner, *states)
    total = queue.db.execute(f'SELECT COUNT(*) FROM auto_cases WHERE {where}', params).fetchone()[0]
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    ids = queue.db.execute(f'SELECT id FROM auto_cases WHERE {where} ORDER BY day DESC,location,id LIMIT ? OFFSET ?',
                           (*params, PAGE_SIZE, page * PAGE_SIZE)).fetchall()
    buttons = []
    for (key,) in ids:
        case = queue.case(key)
        label = f'{client_label(case)} · {location_label(case["location"])} · {date.fromisoformat(case["day"]):%d.%m.%Y}'
        buttons.append([Button(text=label[:110], callback_data=f'watch:case:{key}')])
    kind = 'blocked' if blocked else 'pending'
    if pages > 1:
        buttons.append([Button(text='←', callback_data=f'watch:{kind}:{max(0,page-1)}'),
                        Button(text=f'{page+1}/{pages}', callback_data=f'watch:{kind}:{page}'),
                        Button(text='→', callback_data=f'watch:{kind}:{min(pages-1,page+1)}')])
    if blocked:
        buttons.append([Button(text='Ожидают уточнения', callback_data='watch:pending:0')])
    else:
        count = queue.db.execute("SELECT COUNT(*) FROM auto_cases WHERE owner=? AND chat=? AND state='blocked' AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=auto_cases.owner AND i.location=auto_cases.location)", (owner, owner)).fetchone()[0]
        if count:
            buttons.append([Button(text=f'Требуют проверки: {count}', callback_data='watch:blocked:0')])
    buttons.append([Button(text='↻ Обновить список', callback_data=f'watch:{kind}:{page}')])
    title = 'Требуют проверки' if blocked else 'Ожидают уточнения'
    text = f'{title}: {total}.'
    if total:
        text += f'\nПоказаны {page*PAGE_SIZE+1}–{page*PAGE_SIZE+len(ids)} из {total}.\nВыберите нужный отчёт.'
    elif not blocked:
        text += '\nСейчас вопросов к вам нет.'
    return text, Markup(inline_keyboard=buttons)


def report_card(case):
    title = f'{location_label(case["location"])} · {date.fromisoformat(case["day"]):%d.%m.%Y}\n{client_label(case)}'
    text = title + '\n\nИсходный отчёт:\n' + case_source(case)
    history = json.loads(case['history'])
    answers = [item['content'] for item in history[1:] if item['role'] == 'user']
    if answers:
        text += '\n\nВаши предыдущие уточнения:\n' + '\n\n'.join(answers)
    return text
