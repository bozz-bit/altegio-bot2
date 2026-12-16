"""Reported add-on services (shaving, razor) missing from the Altegio visit are added before payment.

Only services from ADDONS are ever added: the master performed them during the visit
and the report states their price. Everything else still has to match the record.
"""
import copy
import re

from visit_closing import digest, fail, integer, normalized
from visit_goods import read, save_attendance

# Catalog title -> how masters write it in reports.
# Owner 14.12.2026: «Станок» (razor, 5 000) is sold in the visit like shaving (Бухара, Мухаббат/Камола 13.12).
ADDONS = {'Бритье': re.compile(r'\bбри[тд]', re.I), 'Станок': re.compile(r'\bстанок', re.I)}
MAX_ADDON_PRICE = 200_000


RAZOR_WORD = re.compile(r'\bбритв', re.I)
RAZOR_MAX_PRICE = 10_000


def addon_title(name, price=None):
    text = (name or '').casefold().replace('ё', 'е')
    found = [title for title, pattern in ADDONS.items() if pattern.search(text)]
    if found == ['Бритье'] and type(price) is int and 0 < price <= RAZOR_MAX_PRICE and RAZOR_WORD.search(text):
        # Owner 14.12.2026: «бритва 5 000» in a report is the razor sold («Станок»), not shaving (30 000).
        return 'Станок'
    return found[0] if len(found) == 1 else None


def split_addons(parsed):
    """(parsed without add-on services, [{'name': catalog title, 'price': reported price}])."""
    result = copy.deepcopy(parsed)
    addons, rest = [], []
    for service in result.get('main_services') or []:
        title = addon_title(service.get('name'), service.get('price'))
        if title and isinstance(service.get('price'), int) and 0 < service['price'] <= MAX_ADDON_PRICE:
            addons.append({'name': title, 'price': service['price']})
        else:
            rest.append(service)
    if addons:
        result['main_services'] = rest
    return result, addons


def with_addons(parsed, addons):
    result = copy.deepcopy(parsed)
    result['main_services'] = list(result.get('main_services') or []) + [dict(a) for a in addons]
    return result


def missing(appt, addons):
    have = [(normalized(s['name']), s['price']) for s in appt.services]
    result = []
    for addon in addons:
        key = (normalized(addon['name']), addon['price'])
        if key in have:
            have.remove(key)
        else:
            result.append(addon)
    return result


async def catalog_id(alt, title):
    matches = []
    for page in range(1, 101):
        rows = (await alt._request('GET', f'/locations/{alt.location_id}/services', api_version=2,
                                   params={'page': page, 'limit': 100}))['data']
        if not isinstance(rows, list):
            fail('Не удалось проверить каталог услуг.')
        matches.extend(integer(r['id'], positive=True) for r in rows
                       if normalized(r['attributes']['title']) == normalized(title))
        if len(rows) < 100:
            break
    else:
        fail('Каталог услуг загружен не полностью.')
    if len(matches) != 1:
        fail(f'В каталоге филиала не найдена единственная услуга «{title}».')
    return matches[0]


def journal(db):
    db.execute('''CREATE TABLE IF NOT EXISTS visit_service_additions(
        location INTEGER, appointment INTEGER, services TEXT, state TEXT, before_hash TEXT, after_hash TEXT,
        PRIMARY KEY(location, appointment))''')


async def ensure_addons(alt, appt, store, addons):
    """Add the missing add-on lines once; returns the re-read appointment."""
    db = store.db
    journal(db)
    fresh = await alt.validate_actionable(await alt.get_appointment(appt.id))
    todo = missing(fresh, addons)
    signature = repr(sorted((a['name'], a['price']) for a in addons))
    saved = db.execute('SELECT services,state FROM visit_service_additions WHERE location=? AND appointment=?',
                       (alt.location_id, appt.id)).fetchone()
    if saved:
        if saved == (signature, 'verified') and not todo:
            return fresh
        fail('Добавление услуги в визит уже запускалось. До ручной сверки повтор запрещён.')
    if not todo:
        return fresh
    raw = await alt._raw_record(appt.id)
    docs = [d for d in raw.get('documents', []) if d.get('type_id') == 7 and d.get('record_id') == appt.id
            and d.get('company_id') == alt.location_id]
    if len(docs) != 1:
        fail('Не найден единственный документ визита перед добавлением услуги.')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('В визите уже есть оплаты. Услугу автоматически не добавляю.')
    record = await read(alt, fresh)
    lines = []
    for addon in todo:
        lines.append({'id': None, 'composite_service_id': None, 'service_id': await catalog_id(alt, addon['name']),
                      'quantity': 1, 'cost_per_unit': addon['price'], 'manual_cost': addon['price'],
                      'discount_percent': 0})
    if digest(await read(alt, fresh)) != digest(record):
        fail('Перед добавлением услуги изменилась карточка визита.')
    changed = copy.deepcopy(record)
    changed['attendance_service_items'] = record['attendance_service_items'] + lines
    with db:
        db.execute("INSERT INTO visit_service_additions VALUES(?,?,?,'started',?,NULL)",
                   (alt.location_id, appt.id, signature, digest(record)))
    # Once the write is attempted, any failure leaves an unreconciled 'started' row: no automatic repeat.
    await save_attendance(alt, changed, 'attendance_service_items')
    after = await alt.get_appointment(appt.id)
    expected = sorted([(normalized(s['name']), s['price']) for s in fresh.services]
                      + [(normalized(a['name']), a['price']) for a in todo])
    if sorted((normalized(s['name']), s['price']) for s in after.services) != expected:
        fail('Добавление услуги не подтверждено в Altegio. Повтор запрещён; нужна сверка.')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('После добавления услуги в визите появились оплаты. Нужна сверка.')
    with db:
        db.execute("UPDATE visit_service_additions SET state='verified',after_hash=? WHERE location=? AND appointment=?",
                   (digest(await read(alt, after)), alt.location_id, appt.id))
    return after
