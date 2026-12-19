import unittest
from datetime import date

from sheet_report import block, entries_for, parse_days

MAP = {'spreadsheets': [{'id': 'book', 'sheets': [{'name': 'Голд', 'location': 1350398, 'masters': {
    '3009763': {'label': 'Шахзода', 'column': 42}}}]}]}


def row(**kw):
    base = dict(client=1, name='К', time='10:00', staff=3009763, staff_name='Шахзода', new=False, money=0,
                prep=0, ab_n=0, ab_money=0, ab_cert=False, rebooked=False)
    base.update(kw)
    return base


class SheetReportTests(unittest.TestCase):
    def test_gold_12_12_matches_the_owner_hand_entry(self):
        # Owner's sheet: Шахзода, repeat: 3 clients, 1 647 000, 0 memberships (paid by an old prepayment), 1 000 000 for it, 1 rebooked.
        rows = [row(money=647000), row(money=0), row(money=1000000, ab_n=1, ab_money=1000000, ab_cert=True, rebooked=True)]
        self.assertEqual(block(rows, False), [3, 1647000, 0, 0, 0, 1000000, 1])
        self.assertEqual(block(rows, True), [0, 0, 0, 0, 0, 0, 0])

    def test_prepayment_count_from_200000_and_new_membership_counted(self):
        rows = [row(new=True, money=750000, prep=200000, rebooked=True), row(new=True, money=50000, prep=50000),
                row(new=True, money=900000, ab_n=1, ab_money=900000, ab_cert=True)]
        self.assertEqual(block(rows, True), [3, 1700000, 1, 250000, 1, 900000, 1])

    def test_blocks_go_to_master_columns_and_unknown_master_is_reported(self):
        entries, unmapped = entries_for(MAP, 1350398, date(2026, 12, 12), [row(), row(staff=1, staff_name='Новенькая')])
        self.assertEqual([(e['column'], e['date'], e['label']) for e in entries], [(42, '12.12.2026', 'Шахзода'), (52, '12.12.2026', 'Шахзода')])
        self.assertEqual(len(unmapped), 1)
        self.assertIn('Новенькая', unmapped[0])

    def test_two_masters_in_one_block_are_summed(self):
        shared = {'spreadsheets': [{'id': 'book', 'sheets': [{'name': 'С3', 'location': 1313025, 'masters': {
            '1': {'label': 'Наз/Виктория', 'column': 42}, '2': {'label': 'Наз/Виктория', 'column': 42}}}]}]}
        entries, unmapped = entries_for(shared, 1313025, date(2026, 12, 12), [row(staff=1, money=100), row(staff=2, money=200)])
        self.assertEqual([(e['column'], e['values'][:2]) for e in entries], [(42, [0, 0]), (52, [2, 300])])
        self.assertEqual(unmapped, [])

    def test_block_keys_of_all_its_masters_are_sent(self):
        shared = {'spreadsheets': [{'id': 'book', 'sheets': [{'name': 'С3', 'location': 1313025, 'masters': {
            '1': {'label': 'Виктория/Альбина 12.12', 'column': 42, 'keys': ['Виктория']},
            '2': {'label': 'Виктория/Альбина 12.12', 'column': 42, 'keys': ['Альбина']}}}]}]}
        entries, _ = entries_for(shared, 1313025, date(2026, 12, 12), [row(staff=1), row(staff=2)])
        self.assertEqual([e['keys'] for e in entries], [['Виктория', 'Альбина']] * 2)

    def test_moved_block_is_reported_once_and_remembered(self):
        import json, tempfile
        from pathlib import Path
        from sheet_report import block_moves, load_map, remember_moves
        entries = [{'spreadsheet': 'book', 'sheet': 'С3', 'label': 'Наз/Виктория', 'label_column': 42, 'column': 42 + k} for k in (0, 10)]
        results = [{'ok': True, 'label_column': 44, 'label': 'Наз/Виктория/Альбина'}] * 2
        moves = block_moves(entries, results)
        self.assertEqual(moves, {('book', 'С3', 42): ('Наз/Виктория', 44, 'Наз/Виктория/Альбина')})
        self.assertEqual(block_moves(entries, [{'ok': True, 'label_column': 42, 'label': 'Наз/Виктория'}] * 2), {})
        self.assertEqual(block_moves(entries, [{'ok': True}] * 2), {})  # old script: nothing to learn
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'map.json'
            path.write_text(json.dumps({'spreadsheets': [{'id': 'book', 'sheets': [{'name': 'С3', 'location': 1, 'masters': {
                '1': {'label': 'Наз/Виктория', 'column': 42, 'keys': ['Виктория']},
                '2': {'label': 'Наз/Виктория', 'column': 42, 'keys': ['Альбина']},
                '3': {'label': 'Мохинур', 'column': 122, 'keys': ['Мохинур']}}}]}]}), encoding='utf-8')
            remember_moves(moves, path)
            masters = load_map(path)['spreadsheets'][0]['sheets'][0]['masters']
            self.assertEqual([(m['column'], m['label']) for m in masters.values()],
                             [(44, 'Наз/Виктория/Альбина'), (44, 'Наз/Виктория/Альбина'), (122, 'Мохинур')])

    def test_other_branch_writes_nothing(self):
        self.assertEqual(entries_for(MAP, 1, date(2026, 12, 12), [row()]), ([], []))

    def test_days(self):
        today = date(2026, 12, 15)
        self.assertEqual(parse_days('13.12', today), [date(2026, 12, 13)])
        self.assertEqual(parse_days('12.12-14.12', today), [date(2026, 12, 12), date(2026, 12, 13), date(2026, 12, 14)])
        self.assertEqual(parse_days('31.12', today), [date(2025, 12, 31)])


if __name__ == '__main__':
    unittest.main()


class FakeAltegio:
    """Камила, Айбек 12.12: certificates bought in the visit, membership sold in its own document."""
    def __init__(self):
        visit = {'state': {'items': [
            {'id': 25, 'good_id': 1, 'title': 'Сертификат 900 000', 'cost_to_pay_total': 900000},
            {'id': 26, 'good_id': 2, 'title': 'Сертификат 800 000', 'cost_to_pay_total': 800000},
            {'id': 27, 'good_id': None, 'title': '+ предоплата', 'cost_to_pay_total': 200000}],
            'payment_transactions': [{'amount': 1850000, 'sale_item_id': None}],
            'loyalty_transactions': [{'type_id': 8, 'amount': 50000, 'loyalty_certificate_id': 90, 'sale_item_id': 27}]}}
        membership = {'state': {'items': [
            {'id': 73, 'good_id': 3, 'title': 'Комплекс 1 х3 1706100', 'cost_to_pay_total': 1706100}],
            'payment_transactions': [],
            'loyalty_transactions': [{'type_id': 8, 'amount': 900000, 'loyalty_certificate_id': 78, 'sale_item_id': 73},
                                     {'type_id': 8, 'amount': 800000, 'loyalty_certificate_id': 79, 'sale_item_id': 73}]}}
        self.sales = {1: visit, 2: membership}

    async def _request(self, method, path, params=None, **kw):
        if path.startswith('/storages/transactions/'):
            client = {'id': 5}
            return {'data': [{'id': 25, 'document_id': 1, 'type_id': 1, 'client': client, 'loyalty_certificate_id': 78},
                             {'id': 26, 'document_id': 1, 'type_id': 1, 'client': client, 'loyalty_certificate_id': 79},
                             {'id': 73, 'document_id': 2, 'type_id': 1, 'client': client, 'loyalty_abonement_id': 600}]}
        if params and params.get('client_id'):
            return {'data': [{'client': {'id': 5}, 'deleted': False}]}
        return {'data': [{'client': {'id': 5, 'name': 'Камила'}, 'attendance': 1, 'datetime': '2026-12-12T14:00',
                          'staff': {'id': 3150960, 'name': 'Рухсора'}, 'documents': [{'id': 1, 'type_id': 7}],
                          'services': [{'title': 'Акция Подмышки + Бикини за 250000 сум'}]}]}

    async def _sale(self, document):
        return self.sales[document]


class SameDayMembershipTests(unittest.TestCase):
    def test_membership_in_its_own_document_paid_by_todays_certificates(self):
        import asyncio
        from unittest import mock
        import sheet_report
        loyalty = {'certificates': [{'id': 78, 'goods_transaction_id': 25, 'balance': 0},
                                    {'id': 79, 'goods_transaction_id': 26, 'balance': 0},
                                    {'id': 90, 'goods_transaction_id': 11, 'balance': 0}], 'abonements': []}

        async def fake_loyalty(*a, **kw):
            return loyalty
        with mock.patch('loyalty_data.client_loyalty', fake_loyalty), \
                mock.patch.object(sheet_report, 'item_paid_debt', lambda sale, item: 0):
            rows = asyncio.run(sheet_report.client_rows(FakeAltegio(), 1188295, date(2026, 12, 12)))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r['new'], r['money'], r['prep'], r['ab_n'], r['ab_money'], r['ab_cert']),
                         (True, 1850000, 0, 1, 1700000, False))


class PrepaymentOnlyTests(unittest.TestCase):
    """Owner 16.12.2026 (Хилола, Фергана): a prepayment with no visit goes to new-client revenue only."""

    def test_block_adds_money_but_not_clients_or_prepayments(self):
        rows = [row(new=True, money=200000, prep=0),
                row(client=2, new=True, money=250000, prepayment_only=True)]
        self.assertEqual(block(rows, True), [1, 450000, 0, 0, 0, 0, 0])
        self.assertEqual(block(rows, False), [0, 0, 0, 0, 0, 0, 0])

    def test_certificate_document_without_visit_goes_to_next_booking_master(self):
        import asyncio
        import sheet_report

        class Alt:
            async def _request(self, method, path, params=None, **kw):
                return {'data': [{'client': {'id': 7}, 'deleted': False, 'datetime': '2026-12-16T16:00',
                                  'staff': {'id': 2846371, 'name': 'Азиза'}}]}

            async def _sale(self, document):
                return {1: {'state': {'items': [{'id': 9, 'good_id': 4, 'title': 'Сертификат 250 000'}],
                                      'payment_transactions': [{'amount': 250000}]}},
                        2: {'state': {'items': [{'id': 8, 'good_id': None, 'title': 'Акция'}],
                                      'payment_transactions': [{'amount': 100000}]}}}[document]
        goods = [{'client': {'id': 7, 'name': 'Хилола'}, 'loyalty_certificate_id': 3, 'document_id': 1, 'master': {'id': 1, 'title': 'Мика'}},
                 {'client': {'id': 6, 'name': 'Визит'}, 'loyalty_certificate_id': 4, 'document_id': 2},
                 {'client': {'id': 5, 'name': 'Пришла'}, 'loyalty_certificate_id': 5, 'document_id': 1}]
        rows = asyncio.run(sheet_report.prepayment_only_rows(Alt(), 1302760, date(2026, 12, 15), goods, {5}))
        self.assertEqual([(r['client'], r['staff'], r['money'], r['new'], r['prepayment_only']) for r in rows],
                         [(7, 2846371, 250000, True, True)])


class BranchNameTests(unittest.TestCase):
    def test_owner_sees_names_not_ids(self):
        from sheet_report import branch_name
        book = {'spreadsheets': [{'title': 'Самарканд', 'id': 'x', 'sheets': [{'name': 'Мастера 2 2026 ', 'location': 1285969, 'masters': {}}]}]}
        self.assertEqual(branch_name(1285969, book), 'Самарканд (Мастера 2 2026)')
        self.assertNotIn('1285969', branch_name(1285969, book))


class RevenueCheckTests(unittest.TestCase):
    """Owner 18.12.2026: «Выручка со всех клиентов» vs Altegio income, next morning."""
    BOOK = {'spreadsheets': [{'title': 'Б', 'id': 'b', 'sheets': [
        {'name': 'Фергана 2026', 'location': 1302760, 'masters': {}},
        {'name': 'Коканд 2026', 'location': 1323705, 'masters': {}}]}]}

    def run_check(self, results, income, unclosed=None):
        import asyncio
        from unittest import mock
        import sheet_report

        async def read(entries):
            self.assertTrue(all(e['kind'] == 'read_revenue' and e['date'] == '16.12.2026' for e in entries))
            return results

        class Alt:
            def __init__(self, location_id):
                self.location_id = location_id

        async def revenue(alt, loc, day):
            return income[loc]

        async def left(alt, loc, day):
            return (unclosed or {}).get(loc, 0)
        with mock.patch.object(sheet_report, 'altegio_revenue', revenue), mock.patch.object(sheet_report, 'day_unclosed', left):
            return asyncio.run(sheet_report.revenue_mismatches(date(2026, 12, 16), self.BOOK, read=read, alt_factory=Alt))

    def test_only_differing_branches_are_listed(self):
        lines, unclosed = self.run_check([{'ok': True, 'value': 2743000}, {'ok': True, 'value': '1 000 000,00'}],
                                         {1302760: 2743000, 1323705: 1050000}, {1323705: 2})
        self.assertEqual(len(lines), 1)
        self.assertIn('в таблице 1 000 000, в Altegio 1 050 000 (разница -50 000)', lines[0])
        self.assertNotIn('1323705', lines[0])
        self.assertEqual(list(unclosed.values()), [2])

    def test_old_script_asks_to_redeploy_once(self):
        lines, _ = self.run_check([{'ok': False, 'error': 'неполные данные'}] * 2, {1302760: 1, 1323705: 1})
        self.assertEqual(len(lines), 1)
        self.assertIn('обновите скрипт', lines[0])
