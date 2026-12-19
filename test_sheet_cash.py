"""Regressions for the controller discrepancies of 15–18 December."""
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import sheet_report as s

DAY = date(2026, 12, 17)


def receipt(key, amount, doc=1, visit=0):
    return dict(id=key, amount=amount, document_id=doc, client={'id': 5}, visit_id=visit)


class CashTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_records_same_payment_ids(self):
        payments = [receipt(1, 200000, visit=9), receipt(2, 500000, visit=9)]
        alt = SimpleNamespace(_request=AsyncMock(return_value={'data': payments * 2}))
        ledger = await s.cash_receipts(alt, 1, DAY)
        rows = [{'client': 5, 'money': 1400000}]
        self.assertEqual(await s.allocate_cash(alt, 1, DAY, rows, [], ledger, set()), 0)
        self.assertEqual(rows[0]['money'], 700000)
        seen = {}
        self.assertEqual(s.unique_payments(payments, seen), payments)
        self.assertEqual(s.unique_payments(payments, seen), [])
        with self.assertRaises(ValueError):
            s.unique_payments([receipt(1, 300000)], seen)

    async def test_equal_amounts_are_not_duplicates_and_expenses_are_not_income(self):
        data = [receipt(1, 50000), receipt(2, 50000), receipt(3, -20000)]
        alt = SimpleNamespace(_request=AsyncMock(return_value={'data': data}))
        self.assertEqual(await s.altegio_revenue(alt, 1, DAY), 100000)

    async def test_admin_receipt_counted_once_even_with_visit_and_next_day_certificate(self):
        rows = [{'client': 5, 'money': 300000}]
        payments = [receipt(1, 300000, visit=1), receipt(2, 100000, doc=2)]
        self.assertEqual(await s.allocate_cash(None, 1, DAY, rows, [], payments, {2}), 100000)
        self.assertEqual(rows[0]['money'], 300000)
        goods = [dict(document_id=2, client={'id': 5}, loyalty_certificate_id=13, master={'title': 'Мика'})]
        self.assertEqual(await s.allocate_cash(None, 1, DAY, [], goods, [], {2}), 0)
        self.assertEqual(await s.allocate_cash(None, 1, DAY, [], goods, payments[1:], set()), 100000)

    async def test_standalone_membership_requires_verified_assignment(self):
        goods = [dict(document_id=1, client={'id': 5}, loyalty_abonement_id=7,
                      master={'title': 'Лист ожидания', 'id': 1})]
        payments = [receipt(1, 1592000)]
        self.assertEqual(await s.allocate_cash(None, 1, DAY, [], goods, payments, {1}), 1592000)
        with self.assertRaises(ValueError):
            await s.allocate_cash(None, 1, DAY, [], goods, payments, set())

    def test_confirmed_receipts_include_old_sales_but_not_failed_attempts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.sqlite'
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE admin_prepay_documents(document,location);
                CREATE TABLE admin_prepay_sales(document,location,state);
                INSERT INTO admin_prepay_documents VALUES(1,7);
                INSERT INTO admin_prepay_sales VALUES(2,7,'done'),(3,7,'started'),(4,8,'done');
            """)
            db.close()
            with patch.dict('os.environ', BOT_DB_PATH=str(path)):
                self.assertEqual(s.admin_documents(7), {1, 2})

    def test_nukus_shared_block(self):
        rows = [dict(staff=key, new=False, money=amount, prep=0, ab_n=0, ab_money=0, rebooked=False)
                for key, amount in [(3022300, 1000000), (3148870, 100000)]]
        entries, missing = s.entries_for(s.load_map(), 1350399, DAY, rows)
        self.assertFalse(missing)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1]['values'][:2], [2, 1100000])
        self.assertIn('Севара', entries[1]['keys'])

    async def test_unknown_master_blocks_partial_upload(self):
        alt = SimpleNamespace(sheet_admin=0)
        rows = [dict(staff=123, staff_name='Нет блока')]
        with patch.object(s, 'cash_receipts', AsyncMock(return_value=[])), \
                patch.object(s, 'client_rows', AsyncMock(return_value=rows)):
            with self.assertRaisesRegex(ValueError, 'Нет привязки'):
                await s.branch_entries(alt, 1350399, DAY, s.load_map())

    async def test_admin_rejection_never_moves_sales_to_master(self):
        common = dict(sheet='Филиал', spreadsheet='b', date='17.12.2026')
        batch = [dict(common, kind='admins', value=100000), dict(common, values=[0]*7)]
        send = AsyncMock(return_value=[{'ok': False}])
        with patch.object(s, 'collect', AsyncMock(return_value=(batch, [], {}))), patch.object(s, 'send', send):
            result = await s.fill_day(DAY, recheck=True)
        send.assert_awaited_once_with(batch[:1])
        self.assertIn('недоступна', result)

    async def test_formula_after_write_catches_a_stale_master_block(self):
        admin = dict(sheet='Филиал', spreadsheet='b', date='17.12.2026', kind='admins', value=120000)
        send = AsyncMock(side_effect=[[dict(ok=True, before=[120000])], [dict(ok=True, value=240000)]])
        with patch.object(s, 'collect', AsyncMock(return_value=([admin], [], {}))), patch.object(s, 'send', send):
            result = await s.fill_day(DAY, recheck=True)
        self.assertIn('240 000', result)
        self.assertIn('120 000', result)
