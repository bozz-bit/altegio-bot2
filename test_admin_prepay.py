import asyncio
import sqlite3
import unittest
from datetime import date, datetime, timezone, timedelta
from types import SimpleNamespace
from unittest import mock

import admin_prepay
from admin_prepay import parse_message, process_day, run_pass, due_days, quick_sale, ensure_tables
from altegio import AltegioError

TZ = timezone(timedelta(hours=5))
DAY = date(2026, 12, 17)


class ParseTest(unittest.TestCase):
    def test_receipt_amount(self):
        from admin_prepay import receipt_amount
        self.assertEqual(receipt_amount("Summa 50 000 so'm Komissiya 225 so'm Jami 50 225 so'm"), 50000)
        self.assertEqual(receipt_amount("10:00 alif 50 000 so'm ARTEM"), 50000)
        self.assertIsNone(receipt_amount('Списано 350 ₽ Зачислено получателю 45 426,83 UZS'))
        self.assertIsNone(receipt_amount("100 000 so'm и 200 000 so'm"))
        self.assertEqual(receipt_amount('Перевод выполнен 17 дек 19:22 50 000 cyM Комиссия:990 cyM click'), 50000)
        self.assertEqual(receipt_amount('paynet Otkeriwler komissiyasiz Ayina 3 000 000 sum Operatsiya atqarildi 100 000 swm 17.Jeddi'), 100000)
        self.assertEqual(receipt_amount('Перевод на карту click Сумма списания 1169 000 сум Успешно'), 1169000)
        self.assertEqual(receipt_amount('Summa: Komissiya: To\'lov sunmasi: GULKATISHA 18.12.2026 07:16:45 512084974 286,000.00 1,716.00 UZS 287,716.00 UZS'), 286000)
        self.assertEqual(receipt_amount("ötkazildi 50 000 UZS **Komissiya:** 250 so'm **Hisobdan yeçildi:** 50 250 so'm"), 50000)

    def test_double_dot_in_sum(self):
        facts = parse_message('Камола\n+998 91 137-61-55\nНа 25.12 в 12:30\nОплатила 1..169.000 1/3 часть за аб n5 на 3 сеанса\nОплатила 18.12')
        self.assertEqual((facts['kind'], facts['amount']), ('payment', 1169000))

    def test_messages_of_17_12(self):
        cases = {
            'Диера Назарова 20.12 10:00\n97.9821006 \nЗона L за 332.000\nПредоплата 100.000\n\n5.12 была предоплата 232.000 по номеру 93.4907071': ('998979821006', 100000),
            'Санамхон 50.000\n992110999\nДата: 20.12': ('998992110999', 50000),
            'Лола\n+998 93 636-91-33\n\n20.12 12:00\n\nАкция 250тыс\nПредоплата 350р (45тыс)': ('998936369133', 45000),
        }
        for text, (phone, amount) in cases.items():
            facts = parse_message(text)
            self.assertEqual((facts['kind'], facts['phone'], facts['amount']), ('payment', phone, amount), text)
        self.assertEqual(parse_message('Лола\n+998 93 636-91-33\nПредоплата 350р')['kind'], 'unclear')

    def check(self, text, kind, phone=None, amount=None):
        r = parse_message(text)
        self.assertEqual((r['kind'], r['phone'], r['amount']), (kind, phone, amount), (text, r))

    def test_real_admin_messages(self):
        self.check('+998 93 909-08-59 Мадина \nПред по акции 50 тысяч', 'payment', '998939090859', 50000)
        self.check('Сурия 507335969\nПред 41 к по акции', 'payment', '998507335969', 41000)
        self.check('Оплатила остаток по аб 942.000 \n+998 90 597-09-11 Юлдузхон', 'payment', '998905970911', 942000)
        self.check('+998 90 597-09-11 Юлдузхон \nКупила аб 6/5 сделала предоплату 274.000 сум', 'payment', '998905970911', 274000)
        self.check('Ситора\n+998 94 893-27-20\n09.12 в 11:30\nАкция 250\nПред 50', 'payment', '998948932720', 50000)
        self.check('Гули\n+998 77 500-88-83\n18.12 в 12:00\nАкция 371\nРанее была пред 50 + \nПред 120', 'payment', '998775008883', 120000)
        self.check('Ойгул Абдухамидова \nПО 30,000\n959411008\nДата визита 15,12', 'payment', '998959411008', 30000)
        self.check('Айжамал \n+998 91 004-21-09\nНа 14.12 в 20:30\nБикини и подмышки \nПред админу 50.000\nК оплате 150.000', 'payment', '998910042109', 50000)
        self.check('88 007 33 79\nФарангиз \n50 к предоплата', 'payment', '998880073379', 50000)
        self.check('Фарангиз 947730077\nПродажа абонемента зона L/3 \nс промокодом «скидка 100.000»\nПредоплата 200.000\nОстаток 696.000 (оплатит до 15го', 'payment', '998947730077', 200000)
        self.check('Фарангиз 947730077\nАбонемент зона L/3\n\nОплата полностью долга по абонементу 696.000\n\nРанее была предоплата 200.000', 'payment', '998947730077', 696000)
        self.check('Длинур 95.7064999\n16.12 18:20\nВсё тело за 650.000\nОплата полностью', 'payment', '998957064999', 650000)
        self.check('26.12 15:20 Зебохон по акции 250 залог 50к\n944160626', 'payment', '998944160626', 50000)
        self.check('15.12 +998911163336 Кумуш\nОплата 1/3 на абонемент 6(5) 1.592.000 сум', 'payment', '998911163336', 1592000)
        self.check('Махмуджанова Феруза \n93 2180737\n920.000', 'payment', '998932180737', 920000)
        self.check('11.12 \nМубина +998 99 197-44-31 \nпред оплата  - 2.205 000 за аб комплекс 6', 'payment', '998991974431', 2205000)

    def test_unclear_and_refunds_go_to_owner(self):
        self.check('Нозигуль\n998941122333\nВозврат предоплаты за абонимент\n\n200.000', 'refund', '998941122333', None)
        self.check('Бурханова Маърифат\n\n88 404 54 45\n14.12', 'unclear', '998884045445', None)  # sum only on the receipt
        self.check('16.12\n+99891050115 Мубина\nОплатила 332.000 сум за зону Л (1)', 'unclear')  # a digit is missing
        r = parse_message('Влада 97.5082699\nПолностью оплатила 442.500')
        self.assertEqual((r['kind'], r['amount']), ('unclear', 442500))  # not whole thousands
        r = parse_message('Динора 91 099-09-06\nПред 50\nПредоплата 100.000')
        self.assertEqual(r['kind'], 'unclear')
        self.assertIn('несколько сумм', r['reason'])

    def test_name(self):
        self.assertEqual(parse_message('+998 93 909-08-59 Мадина \nПред 50')['name'], 'Мадина')


class FakeClient:
    def __init__(self, messages):
        self.messages = messages  # group → [(id, local datetime, text, photo)]

    async def iter_messages(self, group, offset_date=None, reverse=True):
        for mid, at, text, photo in self.messages.get(group, []):
            if at >= offset_date:
                yield SimpleNamespace(id=mid, date=at, raw_text=text, photo=photo)


def at(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


GROUP, LOC = -1001, 1345570


class DayTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.sales = []
        self.existing = {}
        self.memberships = {}
        self.clients = {'998934230696': [{'id': 7}], '998901112233': [{'id': 8}]}
        self.patches = [
            mock.patch.object(admin_prepay, 'find_client', self.find_client),
            mock.patch.object(admin_prepay, 'certificate_sales', self.day_sales),
            mock.patch.object(admin_prepay, 'prepare_sale', self.prepare),
            mock.patch.object(admin_prepay, 'membership_sales', self.members),
            mock.patch.object(admin_prepay, 'quick_sale', self.sell),
            mock.patch.object(admin_prepay, 'ocr_receipt', self.no_receipt),
            mock.patch.object(admin_prepay, 'near_client', self.no_near),
        ]
        for p in self.patches:
            p.start()
        self.fail_sale = None

    def tearDown(self):
        for p in self.patches:
            p.stop()

    async def no_receipt(self, client, message):
        return ''

    async def no_near(self, alt, phone, name, day):
        return None

    async def find_client(self, alt, phone):
        return self.clients.get(phone, [])

    async def day_sales(self, alt, client, day):
        found = {f'old{i}': v for i, v in enumerate(self.existing.get(client, []))}
        found.update({100 + i + 1: (w.date(), a) for i, (c, a, w) in enumerate(self.sales) if c == client})
        return found

    async def members(self, alt, client, day):
        return self.memberships.get(client, [])

    async def prepare(self, alt, client, amount, seller_name=None):
        return {}

    async def sell(self, alt, client, amount, when, comment, prepared):
        if self.fail_sale:
            raise self.fail_sale
        self.sales.append((client, amount, when))
        return {'document': 100 + len(self.sales)}

    def run_day(self, messages):
        return asyncio.run(process_day(FakeClient({GROUP: messages}), self.db, DAY, TZ,
                                       alt_factory=lambda location_id: SimpleNamespace(location_id=location_id), groups={GROUP: LOC}))

    def test_sum_only_on_receipt_is_read_from_photo(self):
        async def ocr(client, message):
            return "O'tkazma yuborildi 150 000 so'm Komissiya 1050 so'm"
        with mock.patch.object(admin_prepay, 'ocr_receipt', ocr):
            lines = self.run_day([(1, at(9, 25), 'Мафтуна +998 93 423-06-96\nБыла пред админу 50.000\nПеревела оставшуюся сумму', True),
                                  (2, at(9, 30), 'Это 1 оплата или 2?', False)])
        self.assertEqual(self.sales, [(7, 150000, datetime(2026, 12, 17, 9, 25))])
        self.assertIn('(сумма с чека)', '\n'.join(lines))
        self.assertNotIn('Это 1 оплата', '\n'.join(lines))

    def test_unreadable_receipt_goes_to_owner(self):
        async def ocr(client, message):
            return 'Зачислено 45 426,83 UZS'
        with mock.patch.object(admin_prepay, 'ocr_receipt', ocr):
            lines = self.run_day([(1, at(9), 'Нилюфар 93 423 06 96\nАкц бикини', True)])
        self.assertEqual(self.sales, [])
        self.assertIn('ни в тексте, ни на чеке', '\n'.join(lines))

    def test_one_digit_typo_matches_the_booked_client(self):
        async def near(alt, phone, name, day):
            return {'id': 9, 'name': 'Нилюфар', 'phone': '998507925957'} if phone == '998507025957' and name == 'Нилюфар' else None
        with mock.patch.object(admin_prepay, 'near_client', near):
            lines = self.run_day([(1, at(12, 26), 'Нилюфар 507025957\nПред 50.000', True)])
        self.assertEqual([s[:2] for s in self.sales], [(9, 50000)])
        self.assertIn('опечатка в номере', '\n'.join(lines))

    def test_near_client_needs_one_digit_and_same_name(self):
        class Alt:
            location_id = LOC
            async def _request(self, method, path, params=None):
                return {'data': [{'client': {'id': 9, 'name': 'Нилюфар', 'phone': '+998507925957'}},
                                 {'client': {'id': 10, 'name': 'Зарина', 'phone': '998507025958'}},
                                 {'client': {'id': 11, 'name': 'Нилюфар Б', 'phone': '998507111957'}}]}
        real = self.patches[-1].temp_original  # setUp replaces near_client for the other tests
        self.assertEqual(asyncio.run(real(Alt(), '998507025957', 'Нилюфар', DAY))['id'], 9)
        self.assertIsNone(asyncio.run(real(Alt(), '998507025957', 'Мадина', DAY)))

    def test_shared_group_branch_by_client_and_start_day(self):
        homes = {1095098: {'998934230696': [{'id': 7}]}, 1344725: {'998901112233': [{'id': 8}]}}

        async def find(alt, phone):
            return homes.get(alt.location_id, {}).get(phone, [])
        spec = {GROUP: {'title': 'Ташкент (общая группа)', 'from': '2026-12-17', 'locations': [1095098, 1344725]}}
        msgs = [(1, at(10), 'Залина 93 423 06 96 Фуркат 50к', True), (2, at(11), 'Ая 90 111 22 33 пред 50к', True),
                (3, at(12), 'Гуля 97 000 00 00 пред 50к', True)]
        with mock.patch.object(admin_prepay, 'find_client', find), mock.patch('sheet_report.branch_name', lambda loc: f'ф{loc % 10}'):
            lines = asyncio.run(process_day(FakeClient({GROUP: msgs}), self.db, DAY, TZ,
                                            alt_factory=lambda location_id: SimpleNamespace(location_id=location_id), groups=spec))
            later = dict(spec); later[GROUP] = dict(spec[GROUP], **{'from': '2026-12-18'})
            self.assertEqual(asyncio.run(process_day(FakeClient({GROUP: [(9, at(13), 'Нина 93 423 06 96 пред 50к', True)]}), self.db, DAY, TZ,
                                                     alt_factory=lambda location_id: SimpleNamespace(location_id=location_id), groups=later)), [])
        self.assertEqual(sorted(s[:2] for s in self.sales), [(7, 50000), (8, 50000)])
        text = '\n'.join(lines)
        self.assertIn('Ташкент (общая группа)', text)
        self.assertIn('ни в одном филиале группы', text)
        self.assertNotIn('1095098', text)

    def test_text_message_with_phone_and_sum_is_a_payment(self):
        self.run_day([(1, at(11), 'Санамхон 50.000\n934230696\nДата: 20.12', False)])
        self.assertEqual([s[:2] for s in self.sales], [(7, 50000)])

    def test_new_payment_is_sold_on_payment_day_with_message_time(self):
        lines = self.run_day([(1, at(10, 15), 'Залина\n+998 93 423-06-96\nПред 50', True)])
        self.assertEqual(self.sales, [(7, 50000, datetime(2026, 12, 17, 10, 15))])
        self.assertIn('Внесено', lines[0])

    def test_same_client_two_messages_one_sale_and_never_twice(self):
        msgs = [(1, at(10), 'Залина 93 423 06 96\nПред 50', True), (2, at(12), 'Залина 93 423 06 96\nПред за визит еще 100 тыс', True)]
        self.run_day(msgs)
        self.run_day(msgs)
        self.assertEqual([s[:2] for s in self.sales], [(7, 150000)])

    def test_mika_already_entered_is_skipped(self):
        self.existing[7] = [(DAY, 50000)]
        lines = self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertEqual(self.sales, [])
        self.assertTrue(any('Уже были' in l for l in lines))

    def test_different_existing_sale_goes_to_owner(self):
        self.existing[7] = [(DAY, 20000)]
        lines = self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertEqual(self.sales, [])
        self.assertTrue(any('уже есть продажа сертификатов на 20 000' in l for l in lines))

    def test_forgotten_receipt_already_entered_earlier_goes_to_owner(self):
        self.existing[7] = [(DAY - timedelta(days=5), 50000)]
        lines = self.run_day([(1, at(23), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertEqual(self.sales, [])
        self.assertIn('похоже, уже внесено 12.12', '\n'.join(lines))

    def test_membership_sold_outside_visit_goes_to_owner(self):
        self.memberships[7] = [DAY - timedelta(days=1)]
        lines = self.run_day([(1, at(10), 'Залина 93 423 06 96\nОплата 1/3 на абонемент 6(5) 1.592.000 сум', True)])
        self.assertEqual(self.sales, [])
        self.assertIn('продан абонемент вне визита', '\n'.join(lines))

    def test_earlier_sale_of_other_sum_does_not_block(self):
        self.existing[7] = [(DAY - timedelta(days=2), 50000)]
        self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 120', True)])
        self.assertEqual([s[:2] for s in self.sales], [(7, 120000)])

    def test_later_message_of_same_day_after_our_sale(self):
        self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True)])
        self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True), (2, at(23, 40), 'Залина 93 423 06 96\nПред 100', True)])
        self.assertEqual([s[:2] for s in self.sales], [(7, 50000), (7, 100000)])

    def test_unknown_client_refund_text_only_and_unclear(self):
        lines = self.run_day([
            (1, at(9), 'Ая 90 999 99 99\nПред 50', True),
            (2, at(9, 5), 'Нозигуль 998941122333\nВозврат 200.000', True),
            (3, at(9, 6), 'Да проведем', False),
            (4, at(9, 7), 'Бурханова 88 404 54 45\n14.12', True)])
        text = '\n'.join(lines)
        self.assertEqual(self.sales, [])
        self.assertIn('клиент с этим телефоном не найден', text)
        self.assertIn('Возвраты', text)
        self.assertIn('ни в тексте, ни на чеке', text)
        self.assertNotIn('Да проведем', text)

    def test_failed_write_is_unknown_and_not_repeated(self):
        self.fail_sale = AltegioError('Altegio вернул ошибку 500.')
        lines = self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertIn('Результат продажи неизвестен', '\n'.join(lines))
        self.fail_sale = None
        self.run_day([(1, at(10), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertEqual(self.sales, [])
        self.assertEqual(self.db.execute('SELECT state FROM admin_prepay_sales').fetchall(), [('unknown',)])

    def test_other_days_are_not_read(self):
        self.run_day([(1, at(10, day=DAY + timedelta(days=1)), 'Залина 93 423 06 96\nПред 50', True)])
        self.assertEqual(self.sales, [])


class ScheduleTest(unittest.TestCase):
    def test_due_days(self):
        with mock.patch.object(admin_prepay, 'START', date(2026, 12, 17)):
            self.assertEqual(due_days(datetime(2026, 12, 17, 22, 0)), [])
            self.assertEqual(due_days(datetime(2026, 12, 17, 23, 15)), [DAY])
            self.assertEqual(due_days(datetime(2026, 12, 18, 10, 0)), [DAY])

    def test_each_stage_once_and_next_day_after_nine(self):
        db = sqlite3.connect(':memory:')
        calls, notes = [], []

        async def fake_day(client, db_, day, tz, **kw):
            calls.append(day)
            return ['x']

        async def notify(text):
            notes.append(text)
        with mock.patch.object(admin_prepay, 'START', date(2026, 12, 17)), mock.patch.object(admin_prepay, 'process_day', fake_day):
            for now in (datetime(2026, 12, 17, 23, 15), datetime(2026, 12, 17, 23, 50), datetime(2026, 12, 18, 3, 0),
                        datetime(2026, 12, 18, 9, 30), datetime(2026, 12, 18, 12, 0)):
                asyncio.run(run_pass(None, db, TZ, notify, now=now))
        self.assertEqual(calls, [DAY, DAY])
        self.assertEqual(len(notes), 2)

    def test_hearts_on_entered_and_existing_once(self):
        db = sqlite3.connect(':memory:')
        admin_prepay.ensure_tables(db)
        for sale, state in ((1, 'done'), (2, 'already'), (3, 'owner'), (4, 'unknown')):
            db.execute('INSERT INTO admin_prepay_sales(id,state) VALUES (?,?)', (sale, state))
            db.execute('INSERT INTO admin_prepay_messages(group_id,message_id,state,at) VALUES (?,?,?,?)', (-5, sale, f'sale:{sale}', sale))
        db.execute("INSERT INTO admin_prepay_messages(group_id,message_id,state,at) VALUES (-5,9,'owner',9)")
        sent = []

        async def client(request):
            sent.append(request.msg_id)

        async def nap(_):
            pass
        asyncio.run(admin_prepay.heart_entered(client, db, sleep=nap))
        asyncio.run(admin_prepay.heart_entered(client, db, sleep=nap))
        self.assertEqual(sent, [1, 2])


class FakeAlt:
    """Altegio as the «Продать» sale sees it."""
    location_id = LOC

    def __init__(self, cash_only=False, reject_lines=0):
        self.posts, self.cards, self.items, self.paid = [], [], {}, []
        self.cash_only = cash_only
        self.reject_lines = reject_lines  # certificate lines Altegio answers with 400 first

    async def _request(self, method, path, **kw):
        body = kw.get('json')
        if method == 'POST':
            self.posts.append((path, body))
        if method == 'POST' and path.endswith(f'/documents/{LOC}'):
            self.doc = {'id': 55, 'type_id': 1, 'company_id': LOC, 'storage_id': body['storage_id'], 'create_date': body['create_date']}
            return {'data': {'id': 55}}
        if path == f'/storage_operations/documents/{LOC}/55':
            return {'data': self.doc}
        if path.startswith('/loyalty/generate_code'):
            return {'data': {'code': f'C{len(self.items)}'}}
        if method == 'POST' and path.endswith(f'/goods_transactions/{LOC}'):
            if self.reject_lines:
                self.reject_lines -= 1
                raise AltegioError('Altegio вернул ошибку 400.')
            key = 900 + len(self.items)
            self.items[key] = {'id': key, 'document_id': body['document_id'], 'client_id': body['client_id'], 'good_id': body['product_id'],
                               'master_id': body['team_member_id'], 'type_id': 1, 'cost': body['cost']}
            self.cards.append({'id': 3000 + len(self.cards), 'goods_transaction_id': key, 'balance': body['cost']})
            return {'data': {'id': key}}
        if '/goods_transactions/' in path:
            return {'data': self.items[int(path.rsplit('/', 1)[1])]}
        if path.endswith('/sale/55/payment'):
            self.paid.append({'id': 1, 'amount': body['payment']['amount'], 'account_id': body['payment']['method']['account_id']})
            return {'data': {}}
        if '/client/7/loyalty' in path:
            return {'data': {'certificates': list(self.cards), 'abonements': []}}
        raise AssertionError(path)

    async def _sale(self, document):
        total = sum(i['cost'] for i in self.items.values())
        left = total - sum(p['amount'] for p in self.paid)
        accounts = [{'slug': 'account', 'account_id': 1, 'is_applicable': True, 'applicable_amount': left, 'account': {'is_cash': True}}]
        if not self.cash_only:
            accounts.append({'slug': 'account', 'account_id': 2, 'is_applicable': True, 'applicable_amount': left, 'account': {'is_cash': False}})
        return {'payment_methods': accounts, 'state': {'items': list(self.items.values()), 'payment_transactions': list(self.paid), 'loyalty_transactions': []}}


class QuickSaleTest(unittest.TestCase):
    prepared = {'staff': 11, 'before': set(), 'coins': [
        {'product': 1, 'unit': 1, 'storage': 5, 'amount': 100000, 'staff': 11},
        {'product': 2, 'unit': 1, 'storage': 5, 'amount': 20000, 'staff': 11}]}

    def test_sale_on_day_with_certificates_on_seller_paid_by_transfer(self):
        alt = FakeAlt()
        result = asyncio.run(quick_sale(alt, 7, 120000, datetime(2026, 12, 17, 10, 15), 'c', self.prepared))
        self.assertEqual(alt.posts[0][1]['create_date'], '2026-12-17 10:15:00')
        self.assertEqual([b['team_member_id'] for p, b in alt.posts if 'goods_transactions' in p], [11, 11])
        self.assertEqual(alt.paid, [{'id': 1, 'amount': 120000, 'account_id': 2}])
        self.assertEqual(len(result['certificates']), 2)

    def test_rejected_certificate_line_is_retried_once_with_new_code(self):
        alt = FakeAlt(reject_lines=1)
        result = asyncio.run(quick_sale(alt, 7, 120000, datetime(2026, 12, 17, 10, 15), 'c', self.prepared))
        self.assertEqual(len(result['certificates']), 2)
        self.assertEqual(alt.paid[0]['amount'], 120000)
        with self.assertRaises(AltegioError):
            asyncio.run(quick_sale(FakeAlt(reject_lines=2), 7, 120000, datetime(2026, 12, 17, 10, 15), 'c', self.prepared))

    def test_no_transfer_account_stops_before_payment(self):
        alt = FakeAlt(cash_only=True)
        with self.assertRaises(AltegioError):
            asyncio.run(quick_sale(alt, 7, 120000, datetime(2026, 12, 17, 10, 15), 'c', self.prepared))
        self.assertEqual(alt.paid, [])
        self.assertEqual(alt.admin_prepay_document, 55)


class SheetAdminsTest(unittest.TestCase):
    def test_mika_sales_leave_master_revenue_only_when_admins_written(self):
        import sheet_report
        goods = [{'document_id': 1, 'loyalty_certificate_id': 9, 'client': {'id': 7}, 'master': {'id': 3, 'title': 'Мика'}},
                 {'document_id': 2, 'loyalty_certificate_id': 8, 'client': {'id': 6}, 'master': {'id': 4, 'title': 'Анастасия'}}]
        seen = []

        async def fake_rows(alt, loc, day, gs, visited):
            seen.append(sorted(g['document_id'] for g in gs))
            return []

        class Alt:
            location_id = 1
            async def _request(self, method, path, **kw):
                return {'data': []}

            async def _sale(self, document):
                return {'state': {'items': [{'good_id': 1, 'title': 'Сертификат 50 000'}], 'payment_transactions': [{'amount': 50000}]}}
        async def fake_goods(alt, loc, day):
            return goods
        with mock.patch.object(sheet_report, 'day_goods_sales', fake_goods), mock.patch.object(sheet_report, 'prepayment_only_rows', fake_rows):
            asyncio.run(sheet_report.client_rows(Alt(), 1, DAY))
            asyncio.run(sheet_report.client_rows(Alt(), 1, DAY, admins_written=True))
            self.assertEqual(asyncio.run(sheet_report.admin_money(Alt(), goods)), 50000)
        self.assertEqual(seen, [[1, 2], [2]])


if __name__ == '__main__':
    unittest.main()


def test_sale_by_owner_1812():
    from admin_prepay import parse_message
    assert parse_message('Амина\n+998 93 005-64-44\nПред 300к\nПродажа Дилноза')['seller'] == 'Дилноза'
    assert parse_message('Амина\n+998 93 005-64-44\nПред 300к\nПродажа администратора')['seller'] is None
    assert parse_message('Амина\n+998 93 005-64-44\nПред 300к')['seller'] is None
