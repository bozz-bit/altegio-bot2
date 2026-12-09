"""Promo service with a prepayment of 200 000 or more left for a membership or the next procedure.

Owner's rule: the promo service price becomes 0 and the service
«+ предоплата от 100000 сум или покупка абонемента» is added at the promo price.
The visit total stays the same; it is rewritten once, before any payment, and never repeated.
"""
import copy
import re

from visit_addons import catalog_id
from visit_closing import digest, fail, normalized
from visit_goods import read, save_attendance

PREPAYMENT_SERVICE = '+ предоплата от 100000 сум или покупка абонемента'


def is_promo(name):
    return bool(re.match(r'\s*акци', name or '', re.I))


def needs_rewrite(parsed):
    from rules import PROMO_MIN_PLEDGE
    return bool(parsed.get('promo') and not parsed.get('membership_visit') and (parsed.get('pledge') or 0) >= PROMO_MIN_PLEDGE
                and len(parsed.get('main_services') or []) == 1 and (parsed['main_services'][0].get('price') or 0) > 0)


def rewritten(services, price):
    """'todo' / 'done' for the promo line at `price` (other add-on lines such as shaving are left alone), else None."""
    rows = [(s['name'], s['price']) for s in services]
    promos = [r for r in rows if is_promo(r[0])]
    extra = [r for r in rows if normalized(r[0]) == normalized(PREPAYMENT_SERVICE)]
    if len(promos) != 1:
        return None
    if not extra and promos[0][1] == price:
        return 'todo'
    if len(extra) == 1 and extra[0][1] == price and promos[0][1] == 0:
        return 'done'
    return None


def journal(db):
    db.execute('''CREATE TABLE IF NOT EXISTS visit_promo_prepayments(
        location INTEGER, appointment INTEGER, price INTEGER, state TEXT, before_hash TEXT, after_hash TEXT,
        PRIMARY KEY(location, appointment))''')


def reported(appt):
    return [{'name': s['name'], 'price': s['price']} for s in appt.services]


async def ensure_promo_prepayment(alt, appt, store, price):
    """Zero the promo and add the prepayment line once; returns the re-read appointment."""
    db = store.db
    journal(db)
    fresh = await alt.validate_actionable(await alt.get_appointment(appt.id))
    state = rewritten(fresh.services, price)
    saved = db.execute('SELECT price,state FROM visit_promo_prepayments WHERE location=? AND appointment=?',
                       (alt.location_id, appt.id)).fetchone()
    if saved:
        if saved == (price, 'verified') and state == 'done':
            return fresh
        fail('Обнуление акции уже запускалось. До ручной сверки повтор запрещён.')
    if state == 'done':
        return fresh  # already done by hand in Altegio
    if state != 'todo':
        fail(f'Для обнуления акции в визите должна быть одна акционная услуга за {price:,}.'.replace(',', ' '))
    raw = await alt._raw_record(appt.id)
    docs = [d for d in raw.get('documents', []) if d.get('type_id') == 7 and d.get('record_id') == appt.id
            and d.get('company_id') == alt.location_id]
    if len(docs) != 1:
        fail('Не найден единственный документ визита перед обнулением акции.')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('В визите уже есть оплаты. Акцию автоматически не обнуляю.')
    record = await read(alt, fresh)
    items = record['attendance_service_items']
    promo_ids = {x['id'] for x in fresh.services if is_promo(x['name'])}
    targets = [i for i in items if i['service_id'] in promo_ids]
    if len(targets) != 1 or targets[0]['quantity'] != 1 or targets[0]['cost_per_unit'] != price:
        fail('В карточке визита не одна акционная услуга по цене акции.')
    extra_id = await catalog_id(alt, PREPAYMENT_SERVICE)
    if digest(await read(alt, fresh)) != digest(record):
        fail('Перед обнулением акции изменилась карточка визита.')
    changed = copy.deepcopy(record)
    changed['attendance_service_items'] = [
        *(dict(i, cost_per_unit=0, manual_cost=0, discount_percent=0) if i is targets[0] else i for i in items),
        {'id': None, 'composite_service_id': None, 'service_id': extra_id, 'quantity': 1,
         'cost_per_unit': price, 'manual_cost': price, 'discount_percent': 0}]
    with db:
        db.execute("INSERT INTO visit_promo_prepayments VALUES(?,?,?,'started',?,NULL)",
                   (alt.location_id, appt.id, price, digest(record)))
    # Once the write is attempted, any failure leaves an unreconciled 'started' row: no automatic repeat.
    await save_attendance(alt, changed, 'attendance_service_items')
    after = await alt.get_appointment(appt.id)
    if rewritten(after.services, price) != 'done':
        fail('Обнуление акции не подтверждено в Altegio. Повтор запрещён; нужна сверка.')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('После обнуления акции в визите появились оплаты. Нужна сверка.')
    with db:
        db.execute("UPDATE visit_promo_prepayments SET state='verified',after_hash=? WHERE location=? AND appointment=?",
                   (digest(await read(alt, after)), alt.location_id, appt.id))
    return after
