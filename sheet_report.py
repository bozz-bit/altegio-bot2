"""Daily controller statistics written into the owner's Google Sheets.

The bot counts one day per branch and master from Altegio and sends the numbers to a
Google Apps Script web app published by the owner (sheets/Code.gs), which writes them
under the owner's name. Only the seven input cells of each block are written; the
script refuses cells that hold formulas. Rules (owner, 14–15.12.2026):
- new client = a «Акция…» service in the visit; repeat = every other arrived client;
- revenue = cash/transfer received in the visit documents (certificates are older money);
- prepayment = balance left on a certificate sold in the visit, from 10 000; the count
  is prepayments from 200 000; certificates spent the same day are not a prepayment; a certificate bought in a visit
  paid by a membership session first covers that membership's debt, only the rest counts;
- memberships = sold in the visit or to the client that day in a separate document; a
  certificate bought that day and spent on the membership is membership money; for repeat clients only those not paid by an older
  prepayment certificate are counted, but today's money for any membership is revenue
  «с абонементов»;
- rebooked = the client has a later appointment in this branch;
- «Админы» (owner 17.12.2026) = money paid that day in certificate-only sales sold on «Мика»
  (admin prepayments entered from the «Предоплаты» groups). Once that column is written, this
  money is no longer added to a master's new-client revenue.
- revenue check (owner 18.12.2026): the next morning, once the branch's visits are closed, the
  sheet's «Выручка со всех клиентов» for the day is compared with the day's income in Altegio
  (analytics «overall», all money received); the owner gets the list of branches that differ.
"""
import asyncio
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

MAP_PATH = Path(__file__).with_name('sheet_map.json')
PREPAYMENT_MINIMUM = 10_000
PREPAYMENT_COUNTED = 200_000
REPEAT_OFFSET = 10  # repeat-client block starts 10 columns after the new-client block
DAILY_TIME = (23, 30)  # owner 15.12.2026: fill at 23:30 local time
RECHECK_DAYS = 2  # earlier days re-read from Altegio: visits closed late change them
REVENUE_CHECK_FROM = (9, 0)  # next morning: compare once every branch has closed its visits
REVENUE_CHECK_LATEST = (13, 0)  # then compare anyway and name the branches still open
REVENUE_CHECK_EVERY = 30 * 60
ADMIN_SELLER = 'Мика'  # admin prepayments are sold on her (admin_prepay.py)


def load_map(path=MAP_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def kind(title):
    t = (title or '').lower()
    if t.startswith('серт'):
        return 'cert'
    if re.search(r'(^|\s)[хx]\s?\d|абонем', t):
        return 'ab'
    return 'other'


async def _retry(call, attempts=4):
    for attempt in range(attempts):
        try:
            return await call()
        except Exception:
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(2)


def item_paid_debt(sale, item_id):
    """Debt of one sale item. The closing code refuses a document whose sum does not add up;
    for statistics count the payments made to the item instead of giving up the whole branch."""
    from financial_context import item_debt
    try:
        return item_debt(sale, item_id)[0]
    except Exception:
        state = sale['state']
        item = next(i for i in state['items'] if i['id'] == item_id)
        paid = sum(float(t.get('amount') or 0) for key in ('payment_transactions', 'loyalty_transactions')
                   for t in state.get(key) or [] if t.get('sale_item_id') == item_id)
        return max(0, round(float(item['cost_to_pay_total']) - paid))


async def membership_debt(alt, cid, state):
    """Current debt of the memberships whose sessions were used in this sale (0 if unknown)."""
    from financial_context import membership_transaction, selling_branch
    from loyalty_data import client_loyalty
    ids = {t.get('loyalty_abonement_id') for t in state['loyalty_transactions'] if t.get('type_id') in (9, 10)} - {None}
    if not ids:
        return 0
    try:
        loyalty = await _retry(lambda: client_loyalty(alt, cid, membership_statuses=['active', 'wasted']))
        total = 0
        for m in loyalty['abonements']:
            if m.get('id') in ids and m.get('goods_transaction_id'):
                tid = m['goods_transaction_id']
                home = alt
                try:
                    tr = await membership_transaction(alt, tid)
                except Exception:  # sold in another branch: read it there
                    from altegio import Altegio
                    home = Altegio(location_id=await selling_branch(alt, tid))
                    tr = (await home._request('GET', f'/storage_operations/goods_transactions/{home.location_id}/{tid}'))['data']
                sale = await _retry(lambda: home._sale(tr['document_id']))
                total += item_paid_debt(sale, tid)
        return total
    except Exception:
        return 0


async def day_goods_sales(alt, loc, day):
    """Goods sold in the branch that day (memberships, certificates), with client and loyalty ids."""
    rows = []
    for page in range(1, 51):
        data = (await _retry(lambda: alt._request('GET', f'/storages/transactions/{loc}', params={
            'start_date': day.isoformat(), 'end_date': day.isoformat(), 'page': page, 'count': 1000})))['data']
        rows.extend(r for r in data if r.get('type_id') == 1)
        if len(data) < 1000:
            return rows
    raise RuntimeError('Продажи товаров за день загружены не полностью.')


def admin_documents(location):
    """Owner 18.12.2026: sale documents of payments from the prepayment groups (admin_prepay.py), any seller."""
    import sqlite3
    try:
        db = sqlite3.connect(os.getenv('BOT_DB_PATH') or str(Path(__file__).with_name('data') / 'bot.sqlite3'))
        try:
            return {d for (d,) in db.execute('SELECT document FROM admin_prepay_documents WHERE location=?', (location,))}
        finally:
            db.close()
    except sqlite3.Error:
        return set()


def admin_sale(good, documents=frozenset()):
    return ((good.get('master') or {}).get('title') or '').strip() == ADMIN_SELLER or good.get('document_id') in documents


async def admin_money(alt, goods, documents=frozenset()):
    """Money paid in the day's certificate-only sales from the prepayment groups: sold on «Мика» or
    entered by the bot from those groups on another employee («продажа …»)."""
    total = 0
    for document in sorted({g['document_id'] for g in goods if admin_sale(g, documents) and g.get('loyalty_certificate_id') and g.get('document_id')}):
        sale = await _retry(lambda: alt._sale(document))
        state = sale['state']
        if any(i.get('good_id') is None or kind(i.get('title')) != 'cert' for i in state['items']):
            continue
        total += sum(p['amount'] for p in state['payment_transactions'])
    return round(total)


def count_unclosed(records):
    """Visits of the day that are neither arrived nor no-show (waiting list ignored)."""
    return sum(1 for r in records if (r.get('client') or {}).get('id') and not r.get('deleted')
               and r.get('attendance') not in (1, -1)
               and 'ожидани' not in ((r.get('staff') or {}).get('name') or '').lower())


async def day_unclosed(alt, loc, day):
    records = (await _retry(lambda: alt._request('GET', f'/records/{loc}', params={
        'start_date': day.isoformat(), 'end_date': day.isoformat(), 'count': 300})))['data']
    return count_unclosed(records)


async def altegio_revenue(alt, loc, day):
    """Owner: only money that came into the cash accounts that day: visits and quick sales
    (admin prepayments). Not analytics' income: it adds goods paid by certificates (Коканд 18.12:
    6 580 280 against 1 455 000 in the journal)."""
    rows = (await _retry(lambda: alt._request('GET', f'/transactions/{loc}', params={
        'start_date': day.isoformat(), 'end_date': day.isoformat(), 'count': 1000})))['data']
    return round(sum(float(t['amount']) for t in rows if float(t['amount']) > 0))


async def client_rows(alt, loc, day, *, admins_written=False):
    """One row per arrived client of the day: master, new/repeat and the money facts."""
    from loyalty_data import client_loyalty
    goods = await day_goods_sales(alt, loc, day)
    records = (await _retry(lambda: alt._request('GET', f'/records/{loc}', params={'start_date': day.isoformat(), 'end_date': day.isoformat(), 'count': 300})))['data']
    by_client = {}
    for r in records:
        if (r.get('client') or {}).get('id') and not r.get('deleted') and r.get('attendance') == 1:
            by_client.setdefault(r['client']['id'], []).append(r)
    rows = []
    alt.sheet_unclosed = count_unclosed(records)
    for cid, rs in by_client.items():
        rs.sort(key=lambda r: r.get('datetime') or '')
        new = any((s.get('title') or '').lower().startswith('акция') for r in rs for s in r.get('services', []))
        docs = {d['id'] for r in rs for d in r.get('documents', []) if d.get('type_id') == 7}
        mine = [g for g in goods if (g.get('client') or {}).get('id') == cid]
        # Certificates bought today are today's money; a membership sold today in its own document
        # (as the bot and some admins do) belongs to this visit too.
        today_certs = {g['loyalty_certificate_id'] for g in mine if g.get('loyalty_certificate_id')}
        money = prep = ab_n = ab_money = 0
        ab_cert = False
        certmap = balmap = None
        pending, seen_items = sorted(docs), set()
        while pending:
            document = pending.pop(0)
            sale = await _retry(lambda: alt._sale(document))
            state = sale['state']
            seen_items.update(i['id'] for i in state['items'])
            pays = state['payment_transactions']
            money += sum(p['amount'] for p in pays)
            own = [i for i in state['items'] if i.get('good_id') is not None and kind(i.get('title')) == 'cert']
            if own and certmap is None:
                loyalty = await _retry(lambda: client_loyalty(alt, cid, certificate_statuses=['active', 'redeemed', 'expired']))
                certmap = {c.get('goods_transaction_id'): c['id'] for c in loyalty['certificates']}
                balmap = {c['id']: int(float(c.get('balance') or 0)) for c in loyalty['certificates']}
            owncert = {certmap.get(i['id']) for i in own} if own else set()
            spent = {}
            for t in state['loyalty_transactions']:
                if t.get('loyalty_certificate_id'):
                    spent[t['loyalty_certificate_id']] = spent.get(t['loyalty_certificate_id'], 0) + t.get('amount', 0)
            older_certificate = any(k not in owncert and k not in today_certs for k in spent)
            debt_left = None
            covered = {t.get('sale_item_id') for t in state['loyalty_transactions'] if t.get('type_id') in (9, 10)}
            for item in state['items']:
                if item.get('good_id') is None:
                    continue
                k = kind(item.get('title'))
                if k == 'cert':
                    paid = item['cost_to_pay_total'] - item_paid_debt(sale, item['id'])
                    card = certmap.get(item['id'])
                    left = min(max(0, paid - spent.get(card, 0)), balmap.get(card, 0))
                    if balmap.get(card, 0) < paid - spent.get(card, 0):
                        left = 0  # used elsewhere: a certificate that paid a membership debt, not a prepayment
                    if covered and left:
                        # Bought in a membership visit: it pays that membership's debt first; only the rest
                        # (e.g. a pledge for the next membership after the last session) is a prepayment.
                        if debt_left is None:
                            debt_left = await membership_debt(alt, cid, state)
                        used = min(left, debt_left)
                        debt_left -= used
                        left -= used
                    if left >= PREPAYMENT_MINIMUM:
                        prep += left
                elif k == 'ab':
                    ab_n += 1
                    ab_cert = ab_cert or older_certificate
            # Altegio spreads one payment over all unpaid items in proportion. Owner's controllers count
            # the day's money as paying first the services not covered by a membership session (shaving
            # etc.) and certificates bought today; only the rest is money «с абонементов».
            memberships = [i for i in state['items'] if i.get('good_id') is not None and kind(i.get('title')) == 'ab']
            if memberships:
                other = sum(i['cost_to_pay_total'] - item_paid_debt(sale, i['id']) for i in state['items']
                            if i not in memberships and i['id'] not in covered)
                paid_memberships = sum(i['cost_to_pay_total'] - item_paid_debt(sale, i['id']) for i in memberships)
                day_money = sum(p['amount'] for p in pays) + sum(spent.get(k, 0) for k in today_certs)
                ab_money += max(0, min(paid_memberships, day_money - other))
            if not pending:
                pending = sorted({g['document_id'] for g in mine if g.get('loyalty_abonement_id')
                                  and g['id'] not in seen_items and g.get('document_id')} - docs)
                docs |= set(pending)
        future = (await _retry(lambda: alt._request('GET', f'/records/{loc}', params={'client_id': cid, 'start_date': (day + timedelta(days=1)).isoformat(), 'end_date': (day + timedelta(days=730)).isoformat(), 'count': 50})))['data']
        rebooked = any((f.get('client') or {}).get('id') == cid and not f.get('deleted') for f in future)
        staff = rs[0].get('staff') or {}
        rows.append({'client': cid, 'name': rs[0]['client'].get('name'), 'time': (rs[0].get('datetime') or '')[11:16],
                     'staff': staff.get('id'), 'staff_name': staff.get('name'), 'new': new, 'money': round(money),
                     'prep': prep, 'ab_n': ab_n, 'ab_money': round(ab_money), 'ab_cert': ab_cert, 'rebooked': rebooked})
    documents = admin_documents(loc) if admins_written else frozenset()
    rows += await prepayment_only_rows(alt, loc, day, [g for g in goods if not (admins_written and admin_sale(g, documents))], set(by_client))
    return rows


async def prepayment_only_rows(alt, loc, day, goods, visited):
    """Owner 16.12.2026: a client who only left a prepayment that day (a certificate sold in its own
    document, no visit) adds that money to the new-clients revenue of her master, and to nothing else."""
    by_client = {}
    for g in goods:
        cid = (g.get('client') or {}).get('id')
        if cid and cid not in visited and g.get('loyalty_certificate_id') and g.get('document_id'):
            by_client.setdefault(cid, []).append(g)
    rows = []
    for cid, gs in by_client.items():
        money = 0
        for document in sorted({g['document_id'] for g in gs}):
            sale = await _retry(lambda: alt._sale(document))
            state = sale['state']
            if any(i.get('good_id') is None or kind(i.get('title')) != 'cert' for i in state['items']):
                continue  # a visit's own document is counted with that visit
            money += sum(p['amount'] for p in state['payment_transactions'])
        if not money:
            continue
        future = (await _retry(lambda: alt._request('GET', f'/records/{loc}', params={'client_id': cid, 'start_date': (day + timedelta(days=1)).isoformat(), 'end_date': (day + timedelta(days=730)).isoformat(), 'count': 50})))['data']
        future = sorted((f for f in future if (f.get('client') or {}).get('id') == cid and not f.get('deleted')), key=lambda f: f.get('datetime') or '')
        staff = (future[0].get('staff') if future else None) or {'id': (gs[0].get('master') or {}).get('id'), 'name': (gs[0].get('master') or {}).get('title')}
        rows.append({'client': cid, 'name': (gs[0].get('client') or {}).get('name'), 'time': '', 'staff': staff.get('id'),
                     'staff_name': staff.get('name'), 'new': True, 'money': round(money), 'prep': 0, 'ab_n': 0,
                     'ab_money': 0, 'ab_cert': False, 'rebooked': False, 'prepayment_only': True})
    return rows


def block(rows, new):
    """The seven input cells: clients, revenue, prepayments ≥200 000, prepayment sum,
    memberships, membership money today, rebooked."""
    paid = [r for r in rows if r['new'] == new]
    rs = [r for r in paid if not r.get('prepayment_only')]  # prepayment-only money counts in revenue alone
    counted = [r for r in rs if r['ab_n'] and (new or not r['ab_cert'])]
    return [len(rs), sum(r['money'] for r in paid), sum(1 for r in rs if r['prep'] >= PREPAYMENT_COUNTED),
            sum(r['prep'] for r in rs), sum(r['ab_n'] for r in counted), sum(r['ab_money'] for r in rs),
            sum(1 for r in rs if r['rebooked'])]


def entries_for(sheet_map, location, day, rows):
    """Cells to write for one branch and day, plus masters that have no block."""
    entries, unmapped = [], []
    for spreadsheet in sheet_map['spreadsheets']:
        for sheet in spreadsheet['sheets']:
            if sheet['location'] != location:
                continue
            by_block, targets = {}, {}
            for r in rows:
                target = sheet['masters'].get(str(r['staff']))
                if not target:
                    by_block.setdefault(('?', r['staff']), []).append(r)
                    continue
                targets.setdefault(target['column'], dict(target, keys=[]))
                for name in target.get('keys', []):
                    if name not in targets[target['column']]['keys']:
                        targets[target['column']]['keys'].append(name)  # one block may serve several masters
                by_block.setdefault(target['column'], []).append(r)
            for key, rs in by_block.items():
                if isinstance(key, tuple):
                    unmapped.append(f"{sheet['name']}: {rs[0]['staff_name'] or key[1]} ({len(rs)} клиент.)")
                    continue
                target = targets[key]
                for offset, new in ((0, True), (REPEAT_OFFSET, False)):
                    entries.append({'spreadsheet': spreadsheet['id'], 'sheet': sheet['name'], 'date': day.strftime('%d.%m.%Y'),
                                    'label': target['label'], 'label_column': target['column'], 'keys': target['keys'],
                                    'column': target['column'] + offset, 'values': block(rs, new)})
    return entries, unmapped


def block_moves(entries, results):
    """Blocks the script found under another header or column (owner 18.12.2026: the sheets are
    edited by many people; the script finds the master's block by name). One item per block."""
    moves = {}
    for entry, result in zip(entries, results):
        column, label = result.get('label_column'), result.get('label')
        if result.get('ok') and column and label is not None and (column, label) != (entry['label_column'], entry['label']):
            moves[(entry['spreadsheet'], entry['sheet'], entry['label_column'])] = (entry['label'], column, label)
    return moves


def remember_moves(moves, path=MAP_PATH):
    """Store the new header and column in sheet_map.json so the next write finds them at once."""
    if not moves:
        return
    sheet_map = load_map(path)
    for book in sheet_map['spreadsheets']:
        for sheet in book['sheets']:
            for target in sheet['masters'].values():
                move = moves.get((book['id'], sheet['name'], target['column']))
                if move:
                    target['column'], target['label'] = move[1], move[2]
    Path(path).write_text(json.dumps(sheet_map, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def admin_targets(sheet_map, location):
    return [(book['id'], sheet['name']) for book in sheet_map['spreadsheets'] for sheet in book['sheets'] if sheet['location'] == location]


async def admin_entries(day, sheet_map=None):
    """One «Админы» cell per branch sheet; errors per branch."""
    from altegio import Altegio
    sheet_map = sheet_map or load_map()
    entries, errors = [], []
    for loc in sorted({s['location'] for book in sheet_map['spreadsheets'] for s in book['sheets']}):
        try:
            alt = Altegio(location_id=loc)
            value = await admin_money(alt, await day_goods_sales(alt, loc, day), admin_documents(loc))
        except Exception as exc:
            errors.append(f'{branch_name(loc, sheet_map)}: {str(exc)[:120]}')
            continue
        for spreadsheet, sheet in admin_targets(sheet_map, loc):
            entries.append({'kind': 'admins', 'spreadsheet': spreadsheet, 'sheet': sheet, 'date': day.strftime('%d.%m.%Y'),
                            'value': value, 'location': loc})
    return entries, errors


async def collect(day, sheet_map=None, admins_written=frozenset()):
    from altegio import Altegio
    sheet_map = sheet_map or load_map()
    locations = sorted({s['location'] for book in sheet_map['spreadsheets'] for s in book['sheets']})
    entries, unmapped, errors = [], [], []
    unclosed = {}
    for loc in locations:
        try:
            alt = Altegio(location_id=loc)
            rows = await client_rows(alt, loc, day, admins_written=loc in admins_written)
        except Exception as exc:
            errors.append(f'{branch_name(loc, sheet_map)}: {str(exc)[:120]}')
            continue
        if getattr(alt, 'sheet_unclosed', 0):
            unclosed[loc] = alt.sheet_unclosed
        found, missing = entries_for(sheet_map, loc, day, rows)
        entries += found
        unmapped += missing
    collect.unclosed = unclosed
    return entries, unmapped, errors


async def send(entries):
    """POST to the owner's Apps Script web app; the secret never leaves .env."""
    import httpx
    url, secret = os.getenv('SHEETS_WEBAPP_URL', ''), os.getenv('SHEETS_SECRET', '')
    if not url or not secret:
        raise RuntimeError('Не настроена запись в Google Таблицы: в .env нет SHEETS_WEBAPP_URL или SHEETS_SECRET.')
    # One call per sheet: a call for all twelve books outlasts the HTTP timeout. Rewriting
    # the same values is harmless, so a retry after a timeout is safe.
    batches = {}
    for i, e in enumerate(entries):
        batches.setdefault((e['spreadsheet'], e['sheet']), []).append(i)
    results = [None] * len(entries)
    async with httpx.AsyncClient(follow_redirects=True, timeout=300) as client:
        for idx in batches.values():
            batch = [entries[i] for i in idx]
            response = await _retry(lambda: client.post(url, json={'secret': secret, 'entries': batch}), attempts=2)
            try:
                data = response.json()
            except ValueError:
                raise RuntimeError(f'Скрипт таблицы ответил не JSON (HTTP {response.status_code}). Проверьте публикацию веб-приложения.')
            if not data.get('ok'):
                raise RuntimeError(f"Скрипт таблицы отказал: {data.get('error')}")
            for i, result in zip(idx, data['results']):
                results[i] = result
    return results


def _number(value):
    try:
        return round(float(str(value).replace(' ', '').replace(',', '.') or 0))
    except ValueError:
        return None


def branch_name(location, sheet_map=None):
    """Owner 16.12.2026: branches are named, never shown as Altegio ids."""
    from locations import LOCATIONS, short_title
    if location in LOCATIONS:
        return short_title(location)
    for book in (sheet_map or load_map())['spreadsheets']:
        for sheet in book['sheets']:
            if sheet['location'] == location:
                return f"{book['title']} ({sheet['name'].strip()})"
    return f'филиал {location}'


async def fill_day(day, *, recheck=False):
    """Count one day from Altegio and write it; returns a short Russian report for the owner.
    On a recheck only blocks whose numbers changed in Altegio are reported."""
    lines = [f"{'Сверка' if recheck else 'Таблицы контролера'} за {day:%d.%m.%Y}:"]
    changed = 0
    admins, admin_errors = await admin_entries(day)
    written_admins = set()
    if admins:
        results = await send(admins)
        refused = {}
        for entry, result in zip(admins, results):
            if result.get('ok'):
                written_admins.add(entry['location'])
                before = _number((result.get('before') or [''])[0]) or 0
                if entry['value'] and before != entry['value'] and (recheck or before):
                    changed += 1
                    lines.append(f"✏️ {entry['sheet']}, Админы: было {before}, стало {entry['value']}")
            else:
                refused.setdefault(result.get('error'), []).append(entry['sheet'])
        for error, sheets in refused.items():
            if len(sheets) == len(admins):
                lines.append(f'⚠️ Графа «Админы» не записана ({error}): обновите скрипт таблиц sheets/Code.gs. '
                             'Пока деньги админов остаются в выручке мастеров.')
            else:
                lines.append(f"⚠️ «Админы» не записаны ({error}): {', '.join(sheets)}")
    for item in admin_errors:
        lines.append(f'⚠️ «Админы»: Altegio не ответил по филиалу {item}')
    entries, unmapped, errors = await collect(day, admins_written=frozenset(written_admins))
    unclosed = getattr(collect, 'unclosed', {})
    if entries:
        results = await send(entries)
        written = sum(1 for r in results if r.get('ok'))
        moves = block_moves(entries, results)
        for (_, sheet, old_column), (old_label, column, label) in moves.items():
            where = f'столбец {old_column} → {column}' if column != old_column else f'столбец {column}'
            lines.append(f'📝 {sheet}: заголовок блока «{old_label}» → «{label}» ({where}); записал туда и запомнил.')
        try:
            remember_moves(moves)
        except Exception:
            logging.exception('sheet_map update failed')
        for entry, result in zip(entries, results):
            if not result.get('ok'):
                lines.append(f"⚠️ {entry['sheet']}, {entry['label']}: {result.get('error')}")
                continue
            before = [_number(v) for v in result.get('before', [])]
            if any(before) and before != entry['values']:
                changed += 1
                part = 'новые' if (entry['column'] - entry['label_column']) == 0 else 'повторные'
                lines.append(f"✏️ {entry['sheet']}, {entry['label']} ({part}): было {before}, стало {entry['values']}")
        if not recheck:
            lines.append(f'записано блоков: {written} из {len(entries)}.')
        elif not changed and written == len(entries):
            return None  # nothing changed in Altegio for this day
    elif not recheck:
        lines.append('нечего записывать.')
    for item in unmapped:
        lines.append(f'⚠️ Мастер без столбца в таблице, не записан: {item}')
    for item in errors:
        lines.append(f'⚠️ Altegio не ответил по филиалу {item}')
    for loc, count in unclosed.items():
        lines.append(f'⚠️ {branch_name(loc)}: незакрытых визитов {count} — после закрытия цифры обновятся при следующей сверке.')
    return '\n'.join(lines)


def money(value):
    return f'{value:,}'.replace(',', ' ')


async def revenue_mismatches(day, sheet_map=None, *, read=None, alt_factory=None):
    """Branches whose «Выручка со всех клиентов» differs from Altegio's income for `day`.
    Returns (lines, unclosed {branch: visits}); lines are empty when everything matches."""
    if alt_factory is None:
        from altegio import Altegio as alt_factory
    sheet_map = sheet_map or load_map()
    read = read or send
    targets = [(book['id'], sheet['name'], sheet['location']) for book in sheet_map['spreadsheets'] for sheet in book['sheets']]
    results = await read([{'kind': 'read_revenue', 'spreadsheet': book, 'sheet': name, 'date': day.strftime('%d.%m.%Y')}
                          for book, name, _ in targets])
    lines, refused, unclosed = [], {}, {}
    for (book, name, loc), result in zip(targets, results):
        title = branch_name(loc, sheet_map)
        if not result.get('ok'):
            refused.setdefault(result.get('error'), []).append(title)
            continue
        try:
            alt = alt_factory(location_id=loc)
            altegio = await altegio_revenue(alt, loc, day)
            if left := await day_unclosed(alt, loc, day):
                unclosed[title] = left
        except Exception as exc:
            lines.append(f'⚠️ {title}: Altegio не ответил ({str(exc)[:100]})')
            continue
        sheet = _number(result.get('value'))
        if sheet is None:
            lines.append(f"⚠️ {title}: в таблице не число — «{str(result.get('value'))[:40]}»")
        elif sheet != altegio:
            lines.append(f'• {title}: в таблице {money(sheet)}, в Altegio {money(altegio)} (разница {money(sheet - altegio)})')
    for error, titles in refused.items():
        if len(titles) == len(targets):
            lines.append(f'⚠️ Таблицы не прочитаны ({error}): обновите скрипт таблиц sheets/Code.gs.')
        else:
            lines.append(f"⚠️ Не прочитано ({error}): {', '.join(titles)}")
    return lines, unclosed


async def revenue_check_due(day, *, now_time, alt_factory=None):
    """True once every branch has closed the day's visits, or after REVENUE_CHECK_LATEST."""
    if now_time >= REVENUE_CHECK_LATEST:
        return True
    if alt_factory is None:
        from altegio import Altegio as alt_factory
    for loc in sorted({s['location'] for book in load_map()['spreadsheets'] for s in book['sheets']}):
        try:
            if await day_unclosed(alt_factory(location_id=loc), loc, day):
                return False
        except Exception:
            return False  # Altegio silent: try again later, compare anyway at the latest time
    return True


async def revenue_report(day):
    """Refresh the day's blocks from Altegio (late closings), then compare the revenue column."""
    parts = []
    try:
        refill = await fill_day(day, recheck=True)
        if refill:
            parts.append(refill)
    except Exception as exc:
        parts.append(f'❌ Сверка блоков за {day:%d.%m.%Y} не выполнена: {exc}')
    lines, unclosed = await revenue_mismatches(day)
    head = f'💰 Выручка за {day:%d.%m.%Y}: таблицы и Altegio'
    body = ['Не совпадает:', *lines] if lines else ['всё совпадает.']
    if unclosed:
        body.append('Ещё не закрыты визиты: ' + ', '.join(f'{k} — {v}' for k, v in unclosed.items()))
    parts.append(head + '\n' + '\n'.join(body))
    return '\n\n'.join(parts)


def journal(db):
    db.execute('CREATE TABLE IF NOT EXISTS sheet_report_days(day TEXT PRIMARY KEY, done_at TEXT, report TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS sheet_revenue_checks(day TEXT PRIMARY KEY, done_at TEXT, report TEXT)')


async def fill_with_recheck(today):
    """Today's numbers plus a fresh Altegio recheck of the previous days."""
    reports = []
    for offset in range(RECHECK_DAYS, 0, -1):
        try:
            report = await fill_day(today - timedelta(days=offset), recheck=True)
        except Exception as exc:
            report = f'❌ Сверка за {today - timedelta(days=offset):%d.%m.%Y} не выполнена: {exc}'
        if report:
            reports.append(report)
    try:
        reports.append(await fill_day(today))
    except Exception as exc:
        logging.exception('Sheet report failed')
        reports.append(f'❌ Таблицы контролера за {today:%d.%m.%Y} не заполнены: {exc}')
    return '\n\n'.join(reports)


async def run_daily(store, bot, owners, tz):
    """Every day at 23:30 local time: write today, recheck earlier days, report to the owner once."""
    journal(store.db)
    next_revenue_try = 0
    while True:
        now = datetime.now(tz)
        day = now.date()
        yesterday = day - timedelta(days=1)
        checked = store.db.execute('SELECT 1 FROM sheet_revenue_checks WHERE day=?', (yesterday.isoformat(),)).fetchone()
        if ((now.hour, now.minute) >= REVENUE_CHECK_FROM and not checked and os.getenv('SHEETS_WEBAPP_URL')
                and now.timestamp() >= next_revenue_try):
            next_revenue_try = now.timestamp() + REVENUE_CHECK_EVERY
            try:
                ready = await revenue_check_due(yesterday, now_time=(now.hour, now.minute))
                report = await revenue_report(yesterday) if ready else None
            except Exception as exc:
                logging.exception('Revenue check failed')
                report = f'❌ Сверка выручки за {yesterday:%d.%m.%Y} не выполнена: {exc}'
            if report:
                store.db.execute('INSERT OR REPLACE INTO sheet_revenue_checks VALUES(?,?,?)', (yesterday.isoformat(), now.isoformat(), report))
                store.db.commit()
                for owner in owners:
                    try:
                        await bot.send_message(owner, report[:4000])
                    except Exception:
                        logging.exception('Revenue check message failed')
        done = store.db.execute('SELECT 1 FROM sheet_report_days WHERE day=?', (day.isoformat(),)).fetchone()
        if (now.hour, now.minute) >= DAILY_TIME and not done and os.getenv('SHEETS_WEBAPP_URL'):
            report = await fill_with_recheck(day)
            store.db.execute('INSERT OR REPLACE INTO sheet_report_days VALUES(?,?,?)', (day.isoformat(), now.isoformat(), report))
            store.db.commit()
            for owner in owners:
                try:
                    await bot.send_message(owner, report[:4000])
                except Exception:
                    logging.exception('Sheet report message failed')
        await asyncio.sleep(60)


def parse_days(text, today):
    """«13.12» or «12.12-14.12» → dates; year defaults to the current one, never in the future."""
    found = re.findall(r'(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?', text or '')
    days = []
    for d, m, y in found:
        value = date(int(y) if y else today.year, int(m), int(d))
        if value > today:
            value = value.replace(year=value.year - 1)
        days.append(value)
    if len(days) == 2 and '-' in text:
        start, end = sorted(days)
        if (end - start).days > 31:
            raise ValueError('Не больше 31 дня за раз.')
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return days
