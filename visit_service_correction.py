"""Operator-reviewed correction of one unpaid service; unknown saves are never retried."""
import copy

from visit_closing import digest,fail,integer
from visit_goods import read,save_attendance


async def replace_single_service(alt,appt,store,*,expected_id,expected_price,service_id,price,approval,allow_free=False,gift_zone=False):
    for value in (expected_id,service_id):integer(value,positive=True)
    integer(expected_price);integer(price)
    if not isinstance(approval,str) or not 10<=len(approval)<=200 or (price==0 and allow_free is not True):
        fail('Для исправления услуги нужно явное проверенное основание; бесплатная услуга требует отдельного разрешения.')
    fresh=await alt.get_appointment(appt.id)
    if (fresh.client_id,fresh.team_member_id,fresh.dt)!=(appt.client_id,appt.team_member_id,appt.dt):
        fail('Перед исправлением услуги изменились клиент, мастер или дата.')
    await alt.validate_actionable(fresh)
    if len(fresh.services)!=1:fail('Для исправления нужна ровно одна текущая услуга.')
    db=store.db
    db.execute('''CREATE TABLE IF NOT EXISTS visit_price_changes(
        location INTEGER,appointment INTEGER,price INTEGER,state TEXT,before_hash TEXT,after_hash TEXT,
        PRIMARY KEY(location,appointment))''')
    record=await read(alt,fresh)
    saved=db.execute('SELECT price,state,after_hash FROM visit_price_changes WHERE location=? AND appointment=?',(alt.location_id,appt.id)).fetchone()
    if saved:
        if saved==(price,'verified',digest(record)) and (fresh.services[0]['id'],fresh.services[0]['price'])==(service_id,price):return fresh
        fail('Исправление этой услуги уже запускалось; до сверки повтор запрещён.')
    if (fresh.services[0]['id'],fresh.services[0]['price'])!=(expected_id,expected_price):
        fail('Исходная услуга или цена изменились.')
    catalog=(await alt._request('GET',f'/services/{alt.location_id}/{service_id}'))['data']
    if catalog.get('id')!=service_id or catalog.get('active')!=1 or catalog.get('is_multi'):
        fail('Не подтверждена доступность выбранной услуги.')
    base_price = price
    if gift_zone:
        if price != 0 or allow_free is not True:
            fail('Подарочная зона требует подтверждения и нулевого итога.')
        base_price = integer(catalog.get('price_min'), positive=True)
        if integer(catalog.get('price_max')) != base_price:
            fail('Для подарочной зоны нужна однозначная цена из каталога.')
    raw=await alt._raw_record(appt.id)
    docs=[d for d in raw.get('documents',[]) if d.get('type_id')==7 and d.get('record_id')==appt.id and d.get('company_id')==alt.location_id]
    if len(docs)!=1:fail('Не найден единственный документ текущего визита.')
    sale=await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions']:
        fail('При существующих оплатах услуга не исправляется.')
    items=record['attendance_service_items']
    if len(items)!=1 or items[0]['quantity']!=1 or items[0]['service_id']!=expected_id:
        fail('Не подтверждена единственная исходная позиция услуги.')
    if digest(await read(alt,fresh))!=digest(record):fail('Перед сохранением изменилась карточка визита.')
    changed=copy.deepcopy(record)
    changed['attendance_service_items'][0].update(service_id=service_id,cost_per_unit=base_price,manual_cost=base_price,discount_percent=100 if gift_zone else 0)
    with db:db.execute("INSERT INTO visit_price_changes VALUES(?,?,?,'started',?,NULL)",(alt.location_id,appt.id,price,digest(record)))
    await save_attendance(alt,changed,'attendance_service_items')
    verified=await read(alt,fresh);after=await alt.get_appointment(appt.id)
    if gift_zone:
        rows = verified['attendance_service_items']
        if (len(rows) != 1 or integer(rows[0].get('cost_per_unit')) != base_price
                or integer(rows[0].get('discount_percent')) != 100):
            fail('Не подтверждены цена и скидка подарочной зоны. Не повторять до сверки.')
    def stable(value):
        value=copy.deepcopy(value)
        for row in value['attendance_service_items']:
            for key in ('service_id','cost_per_unit','manual_cost','discount_percent'):row.pop(key,None)
            if expected_id != service_id:row.pop('id',None)  # Altegio recreates the service row when its type changes.
        return value
    if digest(stable(record))!=digest(stable(verified)) or len(after.services)!=1 or (after.services[0]['id'],after.services[0]['price'])!=(service_id,price):
        fail('Результат исправления услуги не подтверждён; повтор запрещён.')
    sale=await alt._sale(docs[0]['id'])
    if sale['state']['payment_transactions'] or sale['state']['loyalty_transactions'] or len(sale['state']['items'])!=1 or sale['state']['items'][0].get('service_id')!=service_id or integer(sale['state']['items'][0]['cost_to_pay_total'])!=price:
        fail('После исправления не подтверждены услуга, сумма или отсутствие оплат.')
    with db:db.execute("UPDATE visit_price_changes SET state='verified',after_hash=? WHERE location=? AND appointment=?",(digest(verified),alt.location_id,appt.id))
    return after
