"""Append loyalty products through the same whole-visit save used by Altegio UI."""
import copy

from altegio import AltegioError
from visit_closing import digest, fail, integer

INCLUDES = ('attendance_service_items','attendance_service_items.assistants',
            'attendance_service_items.attendance_service_composite.composite_service',
            'attendance_good_items','attendance_good_items.marks','attendance_good_items.loyalty_abonement',
            'attendance_good_items.loyalty_certificate','resource_instances','labels','comer',
            'custom_field_values','client_notification_settings','duration_details')


def save_record(payload, appt, keep_goods=False):
    rows=payload.get('data')
    if not isinstance(rows,list) or len(rows)!=1 or str(rows[0].get('id'))!=str(appt.id):
        fail('Добавление товара разрешено только в одиночный проверенный визит.')
    row=rows[0]
    a=row['attributes']
    if (a.get('company_id'),a.get('client_id'),a.get('staff_id'))!=(appt.location_id,appt.client_id,appt.team_member_id) or a.get('attendance') not in (1,2) or a.get('activity_id') or a.get('is_sale_bill_printed'):
        fail('Карточка визита изменилась или не допускает продажу абонемента.')
    included={(r['type'],str(r['id'])):r for r in payload.get('included',[])}
    if len(included)!=len(payload.get('included',[])):
        fail('Altegio вернул повторяющиеся данные карточки визита.')

    def related(resource,name,many=False):
        if name not in resource.get('relationships',{}):
            fail('Не удалось прочитать все поля карточки визита. Сохранение отменено.')
        identifiers=resource['relationships'][name]['data']
        if identifiers is None:
            return [] if many else None
        identifiers=identifiers if many else [identifiers]
        try:
            values=[included[(r['type'],str(r['id']))] for r in identifiers]
        except (KeyError,TypeError):
            fail('Не загружена связанная часть карточки визита.')
        return values if many else values[0]

    # Fresh monetary flows start before any product has been added. Existing products
    # (especially previously issued memberships) must never be re-saved or re-issued.
    goods=[]
    for good in related(row,'attendance_good_items',True):
        if not keep_goods:
            fail('В визите уже есть товары. Повторная продажа автоматически не выполняется.')
        # Only certificates this flow has just sold are re-saved, with their code (Altegio: «Gift card number not specified»).
        card=related(good,'loyalty_certificate')
        if card is None or related(good,'loyalty_abonement') is not None or not str(card['attributes'].get('number') or ''):
            fail('В визите есть товар без кода сертификата. Продолжение нужно проверить вручную.')
        f=good['attributes']
        goods.append({'id':integer(good['id'],positive=True),'good_id':f['good_id'],'unit_id':f['unit_id'],'storage_id':f['storage_id'],
                      'staff_id':f['staff_id'],'operation_unit_type':f['operation_unit_type'],'number':str(card['attributes']['number']),
                      'planned_activation_date':None,'marks':[],'quantity':f['quantity'],'cost_per_unit':f['cost_per_unit'],
                      'manual_cost':f['manual_cost'],'discount_percent':f['discount_percent']})
    services=[]
    assistants=[]
    for service in related(row,'attendance_service_items',True):
        fields=service['attributes']
        if related(service,'attendance_service_composite') is not None:
            fail('Составная услуга требует отдельной проверки перед добавлением товара.')
        services.append(dict(id=integer(service['id'],positive=True),composite_service_id=None,
                             **{key:fields[key] for key in ('service_id','quantity','cost_per_unit','manual_cost','discount_percent')}))
        for assistant in related(service,'assistants',True):
            assistants.append(dict(service_id=fields['service_id'],**assistant['attributes']))
    if not services:
        fail('Не получена услуга карточки визита.')
    duration=related(row,'duration_details')['attributes']
    settings=related(row,'client_notification_settings')
    if not settings:
        # Altegio rejects (422) a record saved without them, so stop before any write.
        fail('У клиента нет настроек уведомлений в карточке визита; изменение записи нужно сделать вручную.')
    notifications=settings['attributes']
    custom=related(row,'custom_field_values',True)
    comer=related(row,'comer')
    if comer:
        fail('Визит с дополнительным посетителем требует отдельной проверки.')
    result={k:a[k] for k in ('external_id','staff_id','date','duration','comment','custom_color','clients_count')}
    result.update(id=appt.id,client_id=appt.client_id,
                  attendance_status=a['attendance'],
                  technical_break_duration=duration['technical_break_duration'],
                  resource_instance_ids=[integer(r['id'],positive=True) for r in related(row,'resource_instances',True)],
                  label_ids=[integer(r['id'],positive=True) for r in related(row,'labels',True)],
                  custom_field_values=[{k:r['attributes'][k] for k in ('code','value')} for r in custom],
                  comer=None,client_notification_settings=notifications,
                  is_instant_sms_notification_required=False,assistants=assistants,
                  attendance_service_items=services,attendance_good_items=goods)
    return result


async def read(alt,appt,keep_goods=False):
    payload=await alt._request('GET',f'/locations/{alt.location_id}/attendances/record_{appt.id}/appointments',
                               api_version=2,params=[('include[]',key) for key in INCLUDES])
    return save_record(payload,appt,keep_goods)


async def save_attendance(alt,record,include):
    """Save one attendance record. Owner 2026-12-09: when Altegio refuses with 409 because of an overlap,
    confirm once (like pressing «ОК») — a refused save changed nothing; every caller verifies the result."""
    from altegio import AltegioError
    path=f'/locations/{alt.location_id}/attendance/appointments'
    try:
        return await alt._request('POST',path,api_version=2,json={'records':[record],'ignore_conflicts':False,'include':[include]})
    except AltegioError as exc:
        if 'ошибку 409' not in str(exc):raise
    return await alt._request('POST',path,api_version=2,json={'records':[record],'ignore_conflicts':True,'include':[include]})


async def append(alt,appt,expected,products):
    fresh=await read(alt,appt)
    if digest(fresh)!=digest(expected):
        fail('Перед продажей изменилась карточка визита. Ничего не добавлено.')
    record=copy.deepcopy(fresh)
    record['attendance_good_items']=products
    try:
        await save_attendance(alt,record,'attendance_good_items')
        return
    except AltegioError as exc:
        if len(products)<2 or 'ошибку 400' not in str(exc):raise
    # Owner 2026-12-09: Altegio refused (400) two new certificates in one save but took them one by one.
    # A 400 is a rejected request: confirm nothing was added before going on.
    if digest(await read(alt,appt))!=digest(expected):
        fail('После отказа Altegio карточка визита изменилась. Сертификаты не добавлены повторно.')
    for index,product in enumerate(products):
        if index:
            fresh=await read(alt,appt,keep_goods=True)
            sold=fresh['attendance_good_items']
            if len(sold)!=index or digest(dict(fresh,attendance_good_items=[]))!=digest(expected):
                fail('После добавления сертификата карточка визита изменилась. Остальные не добавлены.')
        record=copy.deepcopy(fresh)
        record['attendance_good_items']=record['attendance_good_items']+[product]
        await save_attendance(alt,record,'attendance_good_items')


def product_line(product,amount,number):
    return {'id':None,'good_id':product['product'],'unit_id':product['unit'],'storage_id':product['storage'],
            'staff_id':product['staff'],'operation_unit_type':'sale','number':number,
            'planned_activation_date':product.get('planned_activation_date'),'marks':[],
            'quantity':1,'cost_per_unit':amount,'manual_cost':amount,'discount_percent':0}
