"""Explicit owner-approved single-service price correction, before all payments."""
import copy

from visit_closing import digest,fail,integer
from visit_goods import read


async def correct_service_price(alt,appt,store,*,expected_price,price):
    price=integer(price,positive=True)
    db=store.db
    db.execute('''CREATE TABLE IF NOT EXISTS visit_price_changes(
        location INTEGER,appointment INTEGER,price INTEGER,state TEXT,before_hash TEXT,after_hash TEXT,
        PRIMARY KEY(location,appointment))''')
    saved=db.execute('SELECT price,state,after_hash FROM visit_price_changes WHERE location=? AND appointment=?',
                     (alt.location_id,appt.id)).fetchone()
    fresh=await alt.get_appointment(appt.id)
    if (fresh.client_id,fresh.team_member_id,fresh.dt)!=(appt.client_id,appt.team_member_id,appt.dt):
        fail('Перед исправлением цены изменились клиент, мастер или дата визита.')
    await alt.validate_actionable(fresh)
    if len(fresh.services)!=1:
        fail('Для исправления цены нужна ровно одна услуга.')
    record=await read(alt,fresh)
    if saved:
        if saved[0]==price and saved[1]=='verified' and saved[2]==digest(record) and fresh.services[0]['price']==price:
            return
        fail('Исправление цены уже запускалось. До ручной сверки повтор запрещён.')
    if fresh.services[0]['price']!=expected_price:
        fail('Исходная цена изменилась. Автоматическое исправление остановлено.')
    raw=await alt._raw_record(appt.id)
    docs=[d for d in raw.get('documents',[]) if d.get('type_id')==7 and d.get('record_id')==appt.id and d.get('company_id')==alt.location_id]
    if len(docs)!=1:fail('Не найден единственный документ визита перед исправлением цены.')
    sale=await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('При существующих оплатах цена автоматически не исправляется.')
    if digest(await read(alt,fresh))!=digest(record):
        fail('Перед исправлением цены изменилась карточка визита.')
    changed=copy.deepcopy(record)
    lines=changed['attendance_service_items']
    if len(lines)!=1 or lines[0]['quantity']!=1 or lines[0]['service_id']!=fresh.services[0]['id']:
        fail('Не подтверждена единственная позиция услуги.')
    lines[0].update(cost_per_unit=price,manual_cost=price,discount_percent=0)
    with db:
        db.execute('INSERT INTO visit_price_changes VALUES(?,?,?,\'started\',?,NULL)',
                   (alt.location_id,appt.id,price,digest(record)))
    # Once a write is attempted, any exception leaves an explicit unreconciled row.
    await alt._request('POST',f'/locations/{alt.location_id}/attendance/appointments',api_version=2,
        json={'records':[changed],'ignore_conflicts':False,'include':['attendance_service_items']})
    verified=await read(alt,fresh)
    after=await alt.get_appointment(appt.id)
    def nonpricing(value):
        value=copy.deepcopy(value)
        for line in value['attendance_service_items']:
            for field in ('cost_per_unit','manual_cost','discount_percent'):line.pop(field,None)
        return value
    if digest(nonpricing(record))!=digest(nonpricing(verified)) or len(after.services)!=1 or after.services[0]['price']!=price:
        fail('Результат исправления цены не подтверждён. Повтор запрещён; нужна сверка.')
    sale=await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions'] or sum(integer(i['cost_to_pay_total']) for i in sale['state']['items'])!=price:
        fail('После исправления цены изменились оплаты или итог документа. Нужна сверка.')
    with db:
        db.execute("UPDATE visit_price_changes SET state='verified',after_hash=? WHERE location=? AND appointment=?",
                   (digest(verified),alt.location_id,appt.id))
