"""One-off: replace the only service of a visit (owner-approved: report wins). Journaled, verified, never retried."""
import asyncio, copy, sys
sys.path.insert(0, '.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_addons import catalog_id, journal
from visit_closing import digest, fail, normalized
from visit_goods import read

LOC, APPT, OLD, NEW, PRICE = 1345570, 677270447, ('комплекс 2', 702000), 'Зона L', 332000


async def main():
    store = Store('data/bot.sqlite3'); db = store.db; journal(db)
    alt = Altegio(location_id=LOC)
    if db.execute('SELECT 1 FROM visit_service_additions WHERE location=? AND appointment=?', (LOC, APPT)).fetchone():
        fail('Изменение услуг уже запускалось для этого визита.')
    fresh = await alt.validate_actionable(await alt.get_appointment(APPT))
    if [(normalized(s['name']), s['price']) for s in fresh.services] != [OLD]:
        fail(f'В визите не одна услуга {OLD}: {fresh.services}')
    raw = await alt._raw_record(APPT)
    docs = [d for d in raw.get('documents', []) if d.get('type_id') == 7 and d.get('record_id') == APPT and d.get('company_id') == LOC]
    if len(docs) != 1: fail('Нет единственного документа визита.')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']: fail('В визите уже есть оплаты.')
    record = await read(alt, fresh)
    new_id = await catalog_id(alt, NEW)
    if len(record['attendance_service_items']) != 1: fail('Не одна позиция услуги.')
    changed = copy.deepcopy(record)
    changed['attendance_service_items'] = [{'id': None, 'composite_service_id': None, 'service_id': new_id, 'quantity': 1,
                                            'cost_per_unit': PRICE, 'manual_cost': PRICE, 'discount_percent': 0}]
    with db:
        db.execute("INSERT INTO visit_service_additions VALUES(?,?,?,'started',?,NULL)", (LOC, APPT, f'replace {OLD}->{NEW} {PRICE}', digest(record)))
    await alt._request('POST', f'/locations/{LOC}/attendance/appointments', api_version=2,
                       json={'records': [changed], 'ignore_conflicts': False, 'include': ['attendance_service_items']})
    after = await alt.get_appointment(APPT)
    got = [(normalized(s['name']), s['price']) for s in after.services]
    if got != [(normalized(NEW), PRICE)]: fail(f'Замена не подтверждена: {got}')
    sale = await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']: fail('Появились оплаты.')
    with db:
        db.execute("UPDATE visit_service_additions SET state='verified',after_hash=? WHERE location=? AND appointment=?",
                   (digest(await read(alt, after)), LOC, APPT))
    print('OK', got)

asyncio.run(main())
