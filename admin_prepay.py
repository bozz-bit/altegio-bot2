"""Admin prepayments from the Telegram folder «Предоплаты» → quick sales of certificates.

Owner 17.12.2026: admins post a receipt photo with the client's phone and name (and usually the
sum) in a per-branch group. Every such payment is a transfer. The bot does what «Мика» did by
hand with the «Продать» button: a sale document on the payment day, certificates for the paid
sum (exact catalog denominations), the seller is «Мика», paid to the transfer account.
Prepayments, membership purchases and membership debt payments are all entered this way.
Refunds and messages whose sum or client is not clear go to the owner as a list.

Nothing is guessed: the sum is read from the message text only (the receipt photo is not read),
the client is found by phone only, and a client-day that already has a certificate-only sale
(made by Мика or anyone else) is never entered again. A write whose result is unknown is never
repeated automatically.
"""
import asyncio
import json
import logging
import re
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

from business_policy import PARAMETERS

MAP_PATH = Path(__file__).with_name('prepay_groups.json')
SELLER = 'Мика'
RUN_AFTER = dtime(23, 10)  # before the 23:30 controller sheets, which count these certificates
START = date.fromisoformat(PARAMETERS.get('admin_prepay_from', '2099-01-01'))


def load_groups(path=MAP_PATH):
    """group → branch id, or for a group shared by several branches {'title', 'locations', 'from'}."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {int(k): (int(v) if isinstance(v, (int, str)) else v) for k, v in data['groups'].items()}


def group_spec(value):
    """(branches, first day read or None, title for the owner when the branch is not known)."""
    if isinstance(value, dict):
        start = date.fromisoformat(value['from']) if value.get('from') else None
        return [int(x) for x in value['locations']], start, value.get('title') or 'общая группа'
    return [int(value)], None, None


def place(location, title=None):
    if location:
        from sheet_report import branch_name
        return branch_name(location)
    return title or 'филиал не определён'


async def resolve_location(alt_factory, locations, phone, name, day):
    """Owner 18.12.2026: Ташкент/Самарканд groups serve several branches. The branch is the one where
    this phone is a client; among several, the one with the client's booking near the payment day;
    else one-digit typo match. Returns (branch, client or None, note) or (None, None, reason)."""
    found = {}
    for loc in locations:
        rows = await find_client(alt_factory(location_id=loc), phone)
        if len(rows) == 1:
            found[loc] = rows[0]
    if len(found) > 1:
        booked = {}
        for loc, row in found.items():
            alt = alt_factory(location_id=loc)
            records = (await alt._request('GET', f'/records/{loc}', params={
                'client_id': row['id'], 'start_date': (day - timedelta(days=3)).isoformat(),
                'end_date': (day + timedelta(days=30)).isoformat(), 'count': 50}))['data']
            if any((r.get('client') or {}).get('id') == row['id'] and not r.get('deleted') for r in records):
                booked[loc] = row
        found = booked if len(booked) == 1 else found
    if len(found) == 1:
        loc, row = next(iter(found.items()))
        return loc, row, ''
    if found:
        return None, None, 'клиент есть в нескольких филиалах группы, записи рядом с датой нет — филиал не понять'
    near = {}
    for loc in locations:
        row = await near_client(alt_factory(location_id=loc), phone, name, day)
        if row:
            near[loc] = row
    if len(near) == 1:
        loc, row = next(iter(near.items()))
        return loc, row, f" (в чате опечатка в номере, в Altegio {row['phone'][3:]})"
    return None, None, 'клиент с этим телефоном не найден ни в одном филиале группы'


# ---------------------------------------------------------------- message text → facts

def clean(text):
    text = (text or '').replace('\xa0', ' ').replace(' ', ' ').replace('‑', '-').replace('–', '-').replace('ё', 'е').replace('Ё', 'Е')
    return re.sub(r'(?<=\d)([.,])\1+(?=\d)', r'\1', text)  # «1..169.000» (Камола 18.12) = 1.169.000


PHONE = re.compile(r'(?<![\d.,])(?:\+?\s*998[\s\-.()]*)?\(?([2-9]\d)\)?[\s\-.]*(\d{3})[\s\-.]*(\d{2})[\s\-.]*(\d{2})(?![\d])')
NUMBER = re.compile(r'(?<![\d/.:,])(\d{1,3}(?:[ .,]\d{3})+|\d+)(?![\d/:])(?![.,]\d)'
                    r'(?:\s*(тысяч\w*|тыс\.?|млн|т(?![а-я])|к(?![а-я])|k(?![a-z])))?', re.I)
KEYWORD = re.compile(r'предоплат\w*|пред(?![а-я])|залог\w*|оплатил\w*|оплачен\w*|оплат[аиу](?![а-я])|внес\w*', re.I)
SHORT_KEYS = re.compile(r'^(?:предоплат|пред|залог|по)', re.I)
SKIP_LINE = re.compile(r'^\s*(?:остаток|акц|ранее|стоимост|к\s*оплате|след|цена)|оплатит|к\s*оплате|стоимост|ранее|была\s+пред|без\s+пред', re.I)
REFUND = re.compile(r'возврат|верн(?:ул|ут)', re.I)
# Owner 18.12.2026: «Продажа Дилноза» — the sale is put on that employee; «продажа администратора» = Мика.
SALE_BY = re.compile(r'продаж[аи]\s+([А-Яа-яЁёA-Za-zЎўҚқҒғҲҳ]+)', re.I)
NOT_A_SELLER = re.compile(r'^(?:админ|администр|абонем|сертиф|акци|аб$|пред)', re.I)


def sale_by(body):
    m = SALE_BY.search(body)
    return None if not m or NOT_A_SELLER.match(m.group(1)) else m.group(1)
RUBLES = re.compile(r'^\s*(?:р|руб\w*|rub)(?![а-яa-z])', re.I)
PAREN_SUM = re.compile(r'\(\s*(\d{1,3}(?:[ .,]\d{3})+|\d+)\s*(тысяч\w*|тыс\.?|т(?![а-я])|к(?![а-я])|k(?![a-z]))?\s*(?:сум)?\s*\)', re.I)


def phones(text):
    found = []
    for m in PHONE.finditer(clean(text)):
        value = '998' + ''.join(m.groups())
        if value not in found:
            found.append(value)
    return found


def _value(token, unit, short_ok):
    digits = re.sub(r'\D', '', token)
    if not digits:
        return None
    value = int(digits)
    grouped = bool(re.search(r'[ .,]', token))
    unit = (unit or '').lower()
    if unit.startswith('млн'):
        return value * 1_000_000 if not grouped else None
    if unit:
        return value * 1000 if not grouped else None
    if grouped:
        return value
    if value < 10_000:
        # Admins write «Пред 50» for 50 000 (Мика entered them so); only after a prepayment word.
        return value * 1000 if short_ok and value >= 1 else None
    return value


def parse_message(text):
    """{'kind': 'payment'|'refund'|'unclear', 'phone', 'amount', 'name', 'reason'} from an admin message."""
    body = clean(text)
    result = {'kind': 'unclear', 'phone': None, 'amount': None, 'name': client_name(body), 'reason': '', 'seller': sale_by(body)}
    # Owner 18.12.2026 (Диера): a phone on a «была предоплата … по номеру …» line is history, not the client.
    found = phones('\n'.join(line for line in body.splitlines() if not SKIP_LINE.search(line))) or phones(body)
    stripped = PHONE.sub(' ', body)
    if REFUND.search(body):
        result.update(kind='refund', reason='возврат', phone=found[0] if len(found) == 1 else None)
        return result
    if len(found) != 1:
        result['reason'] = 'нет телефона клиента' if not found else 'в сообщении несколько телефонов'
        return result
    result['phone'] = found[0]
    amounts = []
    whole_paid = False
    for line in stripped.splitlines():
        if not line.strip() or SKIP_LINE.search(line):
            continue
        key = KEYWORD.search(line)
        upper = re.search(r'(?<![А-Яа-я])ПО(?![А-Яа-я])', line)  # «ПО 30,000» = предоплата
        if upper and (not key or upper.start() < key.start()):
            key = upper
        if not key:
            continue
        if re.search(r'полност', line, re.I):
            whole_paid = True
        short_ok = bool(SHORT_KEYS.match(key.group(0)))
        value = None
        for m in NUMBER.finditer(line, key.end()):
            if not m.group(2) and RUBLES.match(line[m.end():]):
                # «Предоплата 350р (45тыс)» (Лола 17.12): rubles; the sum in sums is in brackets.
                paren = PAREN_SUM.search(line, m.end())
                value = _value(paren.group(1), paren.group(2), False) if paren else None
                if value is None:
                    result['reason'] = 'сумма в рублях, в сумах не указана'
                    return result
                break
            if line[m.start() - 1:m.start()] == '(' or line[m.end(1):m.end(1) + 1] == '(':
                continue  # «6(5)», «( 428 )»: a package or a price note, not the paid sum
            if not m.group(2) and not re.search(r'[ .,]', m.group(1)) and int(m.group(1)) < 10:
                continue  # «на 2 зоны»
            value = _value(m.group(1), m.group(2), short_ok)
            break
        if value is None:
            # «50 к предоплата»: the sum written before the word, nothing else on the line.
            before = list(NUMBER.finditer(line[:key.start()]))
            if len(before) == 1:
                value = _value(before[0].group(1), before[0].group(2), short_ok)
        if value:
            amounts.append(value)
    if not amounts and whole_paid:
        # «Всё тело за 650.000 / Оплата полностью»: the only full sum in the message.
        sums = [_value(m.group(1), m.group(2), False) for line in stripped.splitlines() if not SKIP_LINE.search(line)
                for m in NUMBER.finditer(line)]
        sums = [s for s in sums if s and s >= 10_000]
        if len(set(sums)) == 1:
            amounts = sums[:1]
    if not amounts:
        # «Махмуджанова Феруза / 93 218 07 37 / 920.000»: a line that is only the sum.
        alone = [NUMBER.fullmatch(re.sub(r'\s*(?:сум|so.?m|uzs)\.?$', '', line.strip(), flags=re.I)) for line in stripped.splitlines()]
        alone = [_value(m.group(1), m.group(2), False) for m in alone if m and (m.group(2) or re.search(r'[ .,]', m.group(1)))]
        amounts = [a for a in alone if a]
    if not amounts:
        # «Санамхон 50.000» (Наманган 17.12): a name and the sum alone on one line.
        named = [re.fullmatch(r'[А-Яа-яA-Za-zЎўҚқҒғҲҳʻʼ\' ]{2,}\s(\d{1,3}(?:[ .,]\d{3})+)(?:\s*(?:сум|so.?m|uzs)\.?)?', line.strip(), re.I)
                 for line in stripped.splitlines() if not SKIP_LINE.search(line)]
        amounts = [v for v in (_value(m.group(1), None, False) for m in named if m) if v and v >= 10_000]
    if not amounts:
        # «Севара 50к Фуркат 16.12» (Ташкент): owner 18.12.2026 — every message with a phone is a payment;
        # a sum written with к/тыс anywhere outside history lines.
        amounts = [v for line in stripped.splitlines() if not SKIP_LINE.search(line)
                   for m in NUMBER.finditer(line) if m.group(2) and not m.group(2).lower().startswith('млн')
                   for v in [_value(m.group(1), m.group(2), False)] if v]
    distinct = sorted(set(amounts))
    if not distinct:
        result['reason'] = 'сумма не указана в тексте (только на чеке)'
        return result
    if len(distinct) > 1:
        result['reason'] = 'в тексте несколько сумм: ' + ', '.join(f'{a:,}'.replace(',', ' ') for a in distinct)
        return result
    amount = distinct[0]
    if amount < 1000 or amount % 1000:
        result.update(amount=amount, reason=f'сумма {amount:,} не делится на сертификаты'.replace(',', ' '))
        return result
    result.update(kind='payment', amount=amount)
    return result


# ---------------------------------------------------------------- receipt photo → sum

OCR_MODEL = 'alem/deepseek-ocr'  # owner 18.12.2026: a sum only on the receipt is read from the photo (free alem OCR)
RECEIPT_SUM = re.compile(r'(?<![\d.,])(\d{1,4}(?:[ .,\u00a0]\d{3})+|\d{4,})(?:[.,]\d{2})?\s*(?:so.?m|сум|sum|swm|uzs|cym|сyм|cум)(?![a-zа-я])', re.I)  # «cyM»: Click's «сум» read as Latin
RECEIPT_NOT_PAID = re.compile(r'komissiya|комисси|commission|jami|итого|всего|balans|баланс|остаток|qoldiq|keshbek|кешбэк|cashback'
                              r'|ye.?childi|yechildi|списано|hisobdan|ayina|лимит|limit', re.I)  # sum with commission taken from the card
RECEIPT_MAIN = re.compile(r'summa|сумма|amount|зачислено|o.?tkazma|перевод', re.I)


def receipt_amount(text):
    """The transferred sum from a receipt's OCR text, or None when it is not one clear whole sum.
    The OCR model only transcribes; the sum is chosen here: amounts in so'm/сум/UZS, not commission
    or totals with commission; an amount on a «Summa/Сумма» line wins."""
    found = []
    for m in RECEIPT_SUM.finditer(clean(text)):
        before = text[max(0, m.start() - 25):m.start()]
        if RECEIPT_NOT_PAID.search(before):
            continue
        whole = m.group(0)
        if re.search(r'[.,]\d{2}\s*\D*$', whole) and not re.fullmatch(r'[.,]00', re.search(r'[.,]\d{2}(?=\s*\D*$)', whole).group(0)):
            return None  # kopecks: a converted sum (rubles), not a whole payment
        value = int(re.sub(r'\D', '', m.group(1)))
        found.append((bool(RECEIPT_MAIN.search(before)), value))
    main = {v for flag, v in found if flag}
    values = main or {v for _, v in found}
    if len(values) != 1 and not main:
        # Xazna (Гулхатиша 18.12): labels and values in separate columns. Sum + commission = total:
        # the sum is the larger of the two that add up to a third.
        sums = {int(re.sub(r'\D', '', m.group(1))) for m in re.finditer(r'(?<![\d.,])(\d{1,4}(?:[ ,.]\d{3})+)(?:[.,]00)?(?![\d])', clean(text))}
        values = {a for a in sums for b in sums if b < a and a + b in sums}
    if len(values) != 1:
        return None
    amount = values.pop()
    return amount if amount >= 1000 and amount % 1000 == 0 else None


async def ocr_receipt(client, message):
    """Receipt photo → OCR text through the alem gateway; '' when it cannot be read."""
    import base64, os
    import httpx
    key = os.getenv('TS_API_KEY', '').strip()
    if not key or not message.photo:
        return ''
    data = await client.download_media(message, file=bytes)
    base = os.getenv('TS_BASE_URL', '').strip() or 'https://ts.ree.kz/api/ai/v1'
    body = {'model': OCR_MODEL, 'max_tokens': 800, 'temperature': 0,
            'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': 'OCR this image.'}, {'type': 'image_url',
                         'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(data).decode()}}]}]}
    async with httpx.AsyncClient(timeout=120) as http:
        for pause in (0, 10, 30, 60):  # the gateway answers 429 when receipts come in a burst
            await asyncio.sleep(pause)
            response = await http.post(base + '/chat/completions', headers={'Authorization': 'Bearer ' + key}, json=body)
            if response.status_code != 429:
                break
    if response.status_code != 200:
        logging.warning('Receipt OCR failed: HTTP %s', response.status_code)
        return ''
    return response.json()['choices'][0]['message']['content'] or ''


def client_name(body):
    for line in body.splitlines():
        words = re.sub(r'[\d+()\-.,:/]', ' ', PHONE.sub(' ', line)).split()
        words = [w for w in words if re.fullmatch(r'[А-Яа-яЁёA-Za-zЎўҚқҒғҲҳʻʼ\']{2,}', w)]
        if words and not KEYWORD.search(line) and not re.search(r'акц|(?<![а-яё])абон|(?<![а-яё])аб(?![а-яё])|бикини|подмыш|тело|зона|визит|(?<![а-яё])на\s', line, re.I):
            return ' '.join(words[:3])
    return ''


# ---------------------------------------------------------------- journal

def ensure_tables(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS admin_prepay_messages(group_id INTEGER, message_id INTEGER, location INTEGER,
            day TEXT, kind TEXT, phone TEXT, amount INTEGER, state TEXT, detail TEXT, at REAL, PRIMARY KEY(group_id,message_id))''')
        db.execute('''CREATE TABLE IF NOT EXISTS admin_prepay_sales(id INTEGER PRIMARY KEY, location INTEGER, day TEXT, phone TEXT,
            client INTEGER, amount INTEGER, state TEXT, document INTEGER, detail TEXT, at REAL)''')
        db.execute('CREATE TABLE IF NOT EXISTS admin_prepay_runs(day TEXT, stage TEXT, at REAL, PRIMARY KEY(day,stage))')
        # Owner 18.12.2026: every payment from the prepayment groups goes to the sheet's «Админы» column,
        # whoever the seller is: the sale documents entered (or found already entered) are kept here.
        db.execute('CREATE TABLE IF NOT EXISTS admin_prepay_documents(document INTEGER PRIMARY KEY, location INTEGER, day TEXT, at REAL)')
        db.execute('''CREATE TABLE IF NOT EXISTS admin_prepay_hearts(group_id INTEGER, message_id INTEGER, state TEXT, at REAL,
            PRIMARY KEY(group_id,message_id))''')


# ---------------------------------------------------------------- Altegio

async def find_client(alt, phone):
    rows = (await alt._request('GET', f'/clients/{alt.location_id}', params={'phone': phone}))['data']
    rows = [r for r in rows if re.sub(r'\D', '', str(r.get('phone') or '')) == phone]
    return rows


async def near_client(alt, phone, name, day):
    """Owner 18.12.2026 (Нилюфар, Бухара 2): the admin mistyped one digit. The one client booked in the
    branch from 3 days before to 30 days after the payment whose phone differs in exactly one digit and
    whose name starts like the name in the message; None otherwise."""
    first = (name or '').split()[0].lower() if name else ''
    if len(first) < 3:
        return None
    records = (await alt._request('GET', f'/records/{alt.location_id}', params={
        'start_date': (day - timedelta(days=3)).isoformat(), 'end_date': (day + timedelta(days=30)).isoformat(), 'count': 1000}))['data']
    found = {}
    for record in records:
        client = record.get('client') or {}
        other = re.sub(r'\D', '', str(client.get('phone') or ''))
        if client.get('id') and len(other) == len(phone) and sum(a != b for a, b in zip(other, phone)) == 1 \
                and (client.get('name') or '').lower().replace('ё', 'е').startswith(first[:4]):
            found[client['id']] = {'id': client['id'], 'name': client.get('name'), 'phone': other}
    return next(iter(found.values())) if len(found) == 1 else None


def _norm(name):
    return (name or '').strip().lower().replace('ё', 'е')


async def seller(alt, name=None):
    members = await alt.team_members()
    if name:
        want = _norm(name)
        found = [k for k, n in members.items() if _norm(n) == want] or \
                [k for k, n in members.items() if _norm(n).split()[:1] == [want] or _norm(n).startswith(want)]
        if len(found) != 1:
            from visit_closing import fail
            fail(f'«продажа {name}»: в филиале ' + ('нет такого сотрудника' if not found else 'несколько таких сотрудников'))
        return found[0]
    found = [k for k, n in members.items() if n.strip() == SELLER]
    if len(found) != 1:
        from visit_closing import fail
        fail(f'В филиале не найден единственный сотрудник «{SELLER}».')
    return found[0]


def _created_day(card):
    value = str(card.get('created_date') or '')[:10]
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


LOOKBACK = 14  # admins post forgotten receipts days later; Мика dates them by the receipt


async def certificate_sales(alt, client_id, day):
    """This client's certificate sales outside a visit from LOOKBACK days before `day` to the
    next day: {document: (sale day, total)}. What an admin or Мика already entered."""
    from loyalty_data import client_loyalty
    loyalty = await client_loyalty(alt, client_id, certificate_statuses=['created', 'active', 'expired', 'redeemed'])
    sales = {}
    for card in loyalty['certificates']:
        created = _created_day(card)
        if not created or not day - timedelta(days=LOOKBACK) <= created <= day + timedelta(days=1) or not card.get('goods_transaction_id'):
            continue
        tx = (await alt._request('GET', f'/storage_operations/goods_transactions/{alt.location_id}/{card["goods_transaction_id"]}'))['data']
        if tx.get('deleted') or tx.get('record_id'):
            continue  # sold inside a visit: the cosmetologist's sale, not an admin payment
        document = tx.get('document_id')
        when, total = sales.get(document, (created, 0))
        sales[document] = (when, total + round(float(tx.get('cost') or 0)))
    return sales


async def membership_sales(alt, client_id, day):
    """Days when a membership was sold to this client outside a visit (an admin may have taken
    the payment straight into the membership, as for Кумуш 15.12)."""
    from loyalty_data import client_loyalty
    loyalty = await client_loyalty(alt, client_id, membership_statuses=['active', 'wasted'])
    days = []
    for member in loyalty['abonements']:
        created = _created_day(member)
        if not created or not day - timedelta(days=LOOKBACK) <= created <= day + timedelta(days=1) or not member.get('goods_transaction_id'):
            continue
        tx = (await alt._request('GET', f'/storage_operations/goods_transactions/{alt.location_id}/{member["goods_transaction_id"]}'))['data']
        if not tx.get('deleted') and not tx.get('record_id'):
            days.append(created)
    return sorted(days)


async def prepare_sale(alt, client_id, amount, seller_name=None):
    """Checks before any write: seller, exact certificate denominations, the client's cards now."""
    from visit_checkout import bridge_products
    from loyalty_data import client_loyalty
    staff = await seller(alt, seller_name)
    coins = await bridge_products(alt, amount, staff)
    before = {c['id'] for c in (await client_loyalty(alt, client_id, certificate_statuses=['created', 'active', 'expired', 'redeemed']))['certificates']}
    return {'staff': staff, 'coins': coins, 'before': before}


async def quick_sale(alt, client_id, amount, when, comment, prepared):
    """«Продать»: a sale document on `when`, certificates for `amount` on Мика, paid by transfer.
    Any exception here means the Altegio state is unknown: never repeated automatically."""
    from visit_checkout import split_total
    from visit_closing import due, fail, integer
    from loyalty_data import client_loyalty
    staff, coins = prepared['staff'], prepared['coins']
    storage = coins[0]['storage']
    created = (await alt._request('POST', f'/storage_operations/documents/{alt.location_id}', json={
        'type_id': 1, 'storage_id': storage, 'create_date': when.strftime('%Y-%m-%d %H:%M:%S'), 'comment': comment}))['data']
    document = integer(created.get('id'), positive=True)
    alt.admin_prepay_document = document
    doc = (await alt._request('GET', f'/storage_operations/documents/{alt.location_id}/{document}'))['data']
    if any(doc.get(k) != v for k, v in {'id': document, 'type_id': 1, 'company_id': alt.location_id, 'storage_id': storage}.items()):
        fail('Созданный документ продажи не подтверждён.')
    if str(doc.get('create_date') or '')[:10] != when.date().isoformat():
        fail('Дата документа продажи не совпала с днём оплаты.')
    items = []
    for coin in coins:
        for attempt in (1, 2):
            code = (await alt._request('GET', f'/loyalty/generate_code/{alt.location_id}/{coin["product"]}'))['data']
            code = str(code.get('code') or '').strip() if isinstance(code, dict) else ''
            if not code:
                fail('Не получен код сертификата.')
            try:
                row = (await alt._request('POST', f'/storage_operations/goods_transactions/{alt.location_id}', json={
                    'document_id': document, 'product_id': coin['product'], 'amount': 1, 'cost_per_unit': coin['amount'],
                    'cost': coin['amount'], 'discount': 0, 'unit_id': coin['unit'], 'team_member_id': staff,
                    'client_id': client_id, 'paid': False, 'good_special_number': code}))['data']
                break
            except Exception:
                # т2 Айбек 18.12: a 400 on the certificate line, then the same line with a fresh code went in.
                # Retry once, only if the document shows the line was not added.
                if attempt == 2 or len((await alt._sale(document))['state']['items']) != len(items):
                    raise
        item = integer(row.get('id'), positive=True)
        tx = (await alt._request('GET', f'/storage_operations/goods_transactions/{alt.location_id}/{item}'))['data']
        if any(tx.get(k) != v for k, v in {'id': item, 'document_id': document, 'client_id': client_id,
                                           'good_id': coin['product'], 'master_id': staff, 'type_id': 1}.items()) \
                or round(float(tx.get('cost') or 0)) != coin['amount'] or tx.get('deleted'):
            fail('Позиция сертификата в продаже не подтверждена.')
        items.append(item)
    sale = await alt._sale(document)
    if due(sale) != amount or sale['state']['payment_transactions']:
        fail('Сумма продажи к оплате не совпала с предоплатой.')
    options = [m for m in sale['payment_methods'] if m.get('is_applicable') is True and m.get('slug') == 'account'
               and (m.get('account') or {}).get('is_cash') is False]
    if len(options) != 1:
        fail('Не найдена единственная касса для перевода; продажа создана без оплаты.')
    account = integer(options[0].get('account_id'), positive=True)
    await alt._request('POST', f'/locations/{alt.location_id}/sale/{document}/payment',
                       json={'payment': {'method': {'slug': 'account', 'account_id': account}, 'amount': amount}})
    after = await alt._sale(document)
    paid = after['state']['payment_transactions']
    if split_total(paid) != amount or any(r.get('account_id') != account for r in paid) or due(after) != 0:
        fail('Оплата переводом не подтверждена.')
    cards = (await client_loyalty(alt, client_id, certificate_statuses=['created', 'active', 'expired', 'redeemed']))['certificates']
    issued = [c for c in cards if c['id'] not in prepared['before'] and c.get('goods_transaction_id') in items]
    if len(issued) != len(items) or sum(integer(c.get('balance')) for c in issued) != amount:
        fail('Выданные сертификаты не подтверждены.')
    return {'document': document, 'items': items, 'certificates': [c['id'] for c in issued]}


# ---------------------------------------------------------------- one day

async def day_messages(client, group_id, day, tz):
    """Messages of the payment day with text (owner 18.12.2026: every message with a phone is a
    payment, except «возврат»); albums count once, by their captioned photo."""
    start = datetime.combine(day, dtime(0, 0), tz)
    end = datetime.combine(day + timedelta(days=1), dtime(0, 0), tz)
    found = []
    async for message in client.iter_messages(group_id, offset_date=start, reverse=True):
        if message.date >= end:
            break
        if (message.raw_text or '').strip() and not getattr(message, 'action', None):
            found.append(message)
    return found


def link(group_id, message_id):
    text = str(group_id)
    if text.startswith('-100'):
        return f'https://t.me/c/{text[4:]}/{message_id}'
    return ''


async def process_day(client, db, day, tz, *, alt_factory=None, groups=None):
    """Enter every new admin payment of `day`; returns report lines per branch (empty if nothing new)."""
    from altegio import AltegioError
    if alt_factory is None:
        from altegio import Altegio as alt_factory
    ensure_tables(db)
    groups = groups or load_groups()
    by_client, other = {}, []
    resolved = {}  # (location, phone) → client found while choosing the branch
    for group_id, spec in groups.items():
        locations, start, group_title = group_spec(spec)
        if start and day < start:
            continue  # owner 18.12.2026: Ташкент and Самарканд groups only from that day
        for message in await day_messages(client, group_id, day, tz):
            if db.execute('SELECT 1 FROM admin_prepay_messages WHERE group_id=? AND message_id=?', (group_id, message.id)).fetchone():
                continue
            facts = parse_message(message.raw_text)
            if facts['kind'] == 'unclear' and not facts['phone'] and not message.photo:
                continue  # chatter without a client phone or receipt: not a payment message
            if facts['kind'] == 'unclear' and facts['phone'] and facts['amount'] is None and message.photo:
                try:
                    amount = receipt_amount(await ocr_receipt(client, message))
                except Exception as exc:
                    logging.warning('Receipt OCR failed: %s', type(exc).__name__)
                    amount = None
                if amount:
                    facts.update(kind='payment', amount=amount, reason='', receipt=True)
                else:
                    facts['reason'] = 'сумму не удалось прочитать ни в тексте, ни на чеке'
            location = locations[0] if len(locations) == 1 else None
            if facts['kind'] == 'payment' and location is None:
                try:
                    location, found, note = await resolve_location(alt_factory, locations, facts['phone'], facts['name'], day)
                except Exception as exc:
                    location, found, note = None, None, f'Altegio не ответил ({type(exc).__name__})'
                if location:
                    resolved[(location, facts['phone'])] = (found, note)
                else:
                    facts.update(kind='unclear', reason=note)
            local = message.date.astimezone(tz)
            row = {'group': group_id, 'message': message.id, 'location': location, 'at': local.replace(tzinfo=None),
                   'text': clean(message.raw_text), 'group_title': group_title, **facts}
            if facts['kind'] == 'payment':
                by_client.setdefault((location, facts['phone']), []).append(row)
            else:
                other.append(row)
                with db:
                    db.execute('INSERT INTO admin_prepay_messages VALUES (?,?,?,?,?,?,?,?,?,?)',
                               (group_id, message.id, location, day.isoformat(), facts['kind'], facts['phone'], facts['amount'],
                                'owner', facts['reason'], time.time()))
    done, already, failed = [], [], []
    for (location, phone), rows in sorted(by_client.items()):
        amount = sum(r['amount'] for r in rows)
        title = place(location)
        label = f"{title}: {rows[0]['name'] or 'клиент'} {phone[3:]} — {amount:,}".replace(',', ' ')
        if any(r.get('receipt') for r in rows):
            label += ' (сумма с чека)'
        refs = ', '.join(link(r['group'], r['message']) or f"{r['at']:%H:%M}" for r in rows)
        state, detail, document = 'owner', '', None
        alt = alt_factory(location_id=location)
        with db:
            cursor = db.execute("INSERT INTO admin_prepay_sales(location,day,phone,amount,state,at) VALUES (?,?,?,?,'checking',?)",
                                (location, day.isoformat(), phone, amount, time.time()))
            sale_id = cursor.lastrowid
            db.executemany('INSERT INTO admin_prepay_messages VALUES (?,?,?,?,?,?,?,?,?,?)',
                           [(r['group'], r['message'], location, day.isoformat(), 'payment', phone, r['amount'], f'sale:{sale_id}', '', time.time()) for r in rows])
        client_id = None
        try:
            if (location, phone) in resolved:
                found, note = resolved[(location, phone)]
                clients, label = [found], label + note
            else:
                clients = await find_client(alt, phone)
            if not clients and (near := await near_client(alt, phone, rows[0]['name'], day)):
                clients = [near]
                label += f" (в чате опечатка в номере, в Altegio {near['phone'][3:]})"
            if len(clients) != 1:
                raise AltegioError('клиент с этим телефоном не найден в филиале' if not clients else 'по телефону найдено несколько клиентов')
            client_id = clients[0]['id']
            ours = {d for (d,) in db.execute("SELECT document FROM admin_prepay_sales WHERE location=? AND client=? AND state='done'",
                                              (location, client_id))}
            sales = {d: v for d, v in (await certificate_sales(alt, client_id, day)).items() if d not in ours}
            same_day = sum(total for when, total in sales.values() if when == day)
            earlier = sorted(when for when, total in sales.values() if when != day and total == amount)
            if same_day == amount:
                state, detail = 'already', 'уже внесено'
                with db:
                    db.executemany('INSERT OR IGNORE INTO admin_prepay_documents VALUES (?,?,?,?)',
                                   [(d, location, day.isoformat(), time.time()) for d, (when, total) in sales.items() if when == day and isinstance(d, int)])
                already.append(label)
            elif same_day:
                raise AltegioError(f'у клиента в этот день уже есть продажа сертификатов на {same_day:,}, а в чате {amount:,}'.replace(',', ' '))
            elif earlier:
                raise AltegioError(f'похоже, уже внесено {earlier[-1]:%d.%m} на ту же сумму — проверьте; бот не вносил')
            elif members := await membership_sales(alt, client_id, day):
                raise AltegioError(f'клиенту {members[-1]:%d.%m} продан абонемент вне визита — возможно, оплата уже в нём; проверьте, бот не вносил')
            else:
                who = next((r['seller'] for r in rows if r.get('seller')), None)
                if who:
                    label += f' (продажа {who})'
                prepared = await prepare_sale(alt, client_id, amount, who)
                with db:
                    db.execute("UPDATE admin_prepay_sales SET client=?,state='started',at=? WHERE id=?", (client_id, time.time(), sale_id))
                state = 'started'
                when = datetime.combine(day, rows[0]['at'].time())
                result = await quick_sale(alt, client_id, amount, when, f'lalaser-admin-prepay-{location}-{rows[0]["group"]}-{rows[0]["message"]}', prepared)
                state, document = 'done', result['document']
                with db:
                    db.execute('INSERT OR IGNORE INTO admin_prepay_documents VALUES (?,?,?,?)', (document, location, day.isoformat(), time.time()))
                done.append(label)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, AltegioError) else type(exc).__name__
            if state == 'started':
                state = 'unknown'
                document = getattr(alt, 'admin_prepay_document', None)
                detail = f'{reason}. Результат продажи неизвестен' + (f' (документ {document})' if document else '') + ' — проверьте Altegio, бот не повторяет'
            else:
                state, detail = 'owner', reason
            failed.append(f'{label} — {detail} ({refs})')
        with db:
            db.execute('UPDATE admin_prepay_sales SET client=?,state=?,document=?,detail=?,at=? WHERE id=?',
                       (client_id, state, document, detail, time.time(), sale_id))
    lines = []
    if done:
        lines.append(f'Внесено быстрой продажей на «{SELLER}» (перевод): {len(done)}')
        lines += ['• ' + x for x in done]
    if already:
        lines.append(f'Уже были в Altegio, не вносил повторно: {len(already)}')
        lines += ['• ' + x for x in already]
    if failed:
        lines.append('Не внесены — внесите вручную:')
        lines += ['• ' + x for x in failed]
    refunds = [r for r in other if r['kind'] == 'refund']
    unclear = [r for r in other if r['kind'] != 'refund']
    def describe(r):
        title = place(r['location'], r.get('group_title'))
        first = ' '.join(r['text'].split())[:90]
        return f"• {title}, {r['at']:%H:%M}: «{first}» {link(r['group'], r['message'])}".rstrip()
    if refunds:
        lines.append('Возвраты (бот их не проводит):')
        lines += [describe(r) for r in refunds]
    if unclear:
        lines.append('Не понял сообщение — внесите вручную:')
        lines += [describe(r) + f" — {r['reason']}" for r in unclear]
    return lines


def due_days(now):
    """Today after 23:10 and yesterday (messages after the first pass, or after a restart)."""
    days = [now.date() - timedelta(days=1)]
    if now.time() >= RUN_AFTER:
        days.append(now.date())
    return [d for d in days if d >= START]


async def run_pass(client, db, tz, notify, *, now=None, alt_factory=None, groups=None):
    """Called from the group reader. Each day is processed at most twice: after 23:10 and the next day."""
    ensure_tables(db)
    now = now or datetime.now(tz).replace(tzinfo=None)
    for day in due_days(now):
        stage = 'evening' if day == now.date() else 'next_day'
        if db.execute('SELECT 1 FROM admin_prepay_runs WHERE day=? AND stage=?', (day.isoformat(), stage)).fetchone():
            continue
        if stage == 'next_day' and now.time() < dtime(9, 0):
            continue  # late-night messages of yesterday are entered in the morning
        lines = await process_day(client, db, day, tz, alt_factory=alt_factory, groups=groups)
        with db:
            db.execute('INSERT OR REPLACE INTO admin_prepay_runs VALUES (?,?,?)', (day.isoformat(), stage, time.time()))
        if lines:
            try:
                await notify(f'💳 Предоплаты админов за {day:%d.%m.%Y}\n' + '\n'.join(lines))
            except Exception:
                logging.warning('Admin prepayment summary not delivered')
    await heart_entered(client, db)


async def heart_entered(client, db, *, sleep=asyncio.sleep, limit=3):
    """Owner 18.12.2026: a heart on every prepayment message that is in Altegio (entered by the bot
    or already there). A few per pass, like report hearts; FloodWait goes to the reader's backoff."""
    from telethon import functions, types, errors
    from night_close import HEART, HEART_PAUSE
    ensure_tables(db)
    rows = db.execute('''SELECT m.group_id, m.message_id FROM admin_prepay_messages m
        JOIN admin_prepay_sales s ON m.state = 'sale:' || s.id
        WHERE s.state IN ('done','already') AND NOT EXISTS(SELECT 1 FROM admin_prepay_hearts h
            WHERE h.group_id=m.group_id AND h.message_id=m.message_id)
        ORDER BY m.at LIMIT ?''', (limit,)).fetchall()
    sent = 0
    for group_id, message_id in rows:
        try:
            await client(functions.messages.SendReactionRequest(
                peer=group_id, msg_id=message_id, reaction=[types.ReactionEmoji(emoticon=HEART)]))
            state = 'sent'
            sent += 1
        except errors.FloodWaitError:
            raise
        except Exception as exc:  # deleted message, reactions off: never retry this one
            state = 'failed:' + type(exc).__name__
        with db:
            db.execute('INSERT OR REPLACE INTO admin_prepay_hearts VALUES (?,?,?,?)', (group_id, message_id, state, time.time()))
        await sleep(HEART_PAUSE)
    return sent
