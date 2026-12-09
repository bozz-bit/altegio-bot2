"""Контракты чтения и неявки: только искусственные ответы, без настоящего API."""
import copy
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from altegio import Altegio, AltegioError, same_name
from executor import execute_no_show
from storage import Store

LOCATION = 1309808
DAY = date(2020, 1, 2)


def raw_appointment(record_id=10):
    return {"id": record_id, "company_id": LOCATION, "staff_id": 30,
            "client": {"id": 20, "name": "Тестовая", "surname": "Клиентка", "phone": "private", "email": "private"},
            "staff": {"id": 30, "name": "Мастер"}, "date": "2020-01-02 09:00:00",
            "services": [{"id": 40, "title": "ЛЭ Комплекс 1", "cost": 100000}],
            "attendance": 2, "visit_id": 50, "deleted": False,
            "finance_transactions": [], "loyalty_transactions": [], "is_sale_bill_printed": False}


def appointment():
    return Altegio(LOCATION)._appointment(raw_appointment())


class AltegioReadTests(unittest.IsolatedAsyncioTestCase):
    async def test_minimal_snapshot_has_no_contacts(self):
        result = appointment()
        self.assertEqual(result.phone, "")
        self.assertEqual(result.client_name, "Тестовая Клиентка")
        self.assertEqual(result.services[0]["price"], 100000)
        self.assertTrue(result.payment_check_complete)

    async def test_fractional_price_is_not_rounded(self):
        raw = raw_appointment()
        raw["services"][0]["cost"] = 100000.25
        self.assertIsNone(Altegio(LOCATION)._appointment(raw).services[0]["price"])

    async def test_wrong_location_is_rejected(self):
        with self.assertRaises(AltegioError):
            Altegio(999)._appointment(raw_appointment())

    async def test_list_pages_and_filters_deleted_and_other_days(self):
        alt = Altegio(LOCATION)
        first = [raw_appointment(i) for i in range(1, 101)]
        other_day = dict(raw_appointment(101), date="2020-01-03 09:00:00")
        deleted = dict(raw_appointment(102), deleted=True)
        with patch.object(alt, "_request", new=AsyncMock(side_effect=[
            {"data": first, "meta": {"total_count": 102}},
            {"data": [other_day, deleted], "meta": {"total_count": 102}},
        ])) as request:
            rows = await alt.list_appointments(DAY)
        self.assertEqual(len(rows), 100)
        self.assertEqual(request.await_args_list[1].kwargs["params"]["page"], 2)
        self.assertEqual(request.await_args_list[0].kwargs["params"]["start_date"], DAY.isoformat())

    async def test_repeated_page_does_not_silently_return_partial_list(self):
        alt = Altegio(LOCATION)
        payload = {"data": [raw_appointment()], "meta": {"total_count": 2}}
        with patch.object(alt, "_request", new=AsyncMock(return_value=payload)):
            with self.assertRaises(AltegioError):
                await alt.list_appointments(DAY)

    def test_same_name_ignores_word_order(self):
        self.assertTrue(same_name("Хакимов Сардорбек", "Сардорбек Хакимов"))
        self.assertTrue(same_name("Хакимов", "Хакимов Сардорбек"))
        self.assertFalse(same_name("Хакимов Сардорбек", "Хакимов Бобур"))

    async def test_same_name_and_time_require_explicit_selection(self):
        alt = Altegio(LOCATION)
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock(return_value=[appointment(), replace(appointment(), id=11)])):
            with self.assertRaises(AltegioError):
                await alt.find_appointment("Тестовая", DAY, "09:00")

    async def test_get_checks_returned_id(self):
        alt = Altegio(LOCATION)
        with patch.object(alt, "_request", new=AsyncMock(return_value={"data": raw_appointment(11)})):
            with self.assertRaises(AltegioError):
                await alt.get_appointment(10)


class NoShowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        mock = patch.object(Altegio, "working_masters", new=AsyncMock(return_value={30: "Мастер"}))
        mock.start()
        self.addCleanup(mock.stop)

    async def test_prepare_is_read_only_and_checks_group(self):
        alt, expected = Altegio(LOCATION), appointment()
        with patch.object(alt, "get_appointment", new=AsyncMock(return_value=expected)), patch.object(alt, "_request", new=AsyncMock(return_value={"data": [{"id": "10"}]})) as request:
            self.assertEqual(await alt.prepare_no_show(expected), expected)
            self.assertEqual(request.await_args.args[0], "GET")
            self.assertEqual(request.await_args.kwargs["api_version"], 2)

    async def test_money_status_future_or_changed_identity_prevents_post(self):
        expected = appointment()
        future = (datetime.now() + timedelta(days=2)).isoformat()
        for current in (replace(expected, has_payments=True), replace(expected, payment_check_complete=False),
                        replace(expected, receipt_printed=True), replace(expected, attendance=1), replace(expected, attendance=0),
                        replace(expected, attendance=-1), replace(expected, deleted=True),
                        replace(expected, client_id=21), replace(expected, starts_at=future)):
            with self.subTest(current=current):
                alt = Altegio(LOCATION)
                with patch.object(alt, "get_appointment", new=AsyncMock(return_value=current)), patch.object(alt, "_request", new=AsyncMock()) as request:
                    with self.assertRaises(AltegioError):
                        await alt.prepare_no_show(current if current.starts_at == future else expected)
                    request.assert_not_awaited()

    async def test_related_appointments_prevent_post(self):
        alt, expected = Altegio(LOCATION), appointment()
        with patch.object(alt, "get_appointment", new=AsyncMock(return_value=expected)), patch.object(alt, "_request", new=AsyncMock(return_value={"data": [{"id": "10"}, {"id": "11"}]})) as request:
            with self.assertRaises(AltegioError):
                await alt.prepare_no_show(expected)
            self.assertEqual([c.args[0] for c in request.await_args_list], ["GET"])

    async def test_post_sends_only_attendance_and_verifies_readback(self):
        alt, expected = Altegio(LOCATION), appointment()
        with patch.object(alt, "prepare_no_show", new=AsyncMock(return_value=expected)), patch.object(alt, "_request", new=AsyncMock(return_value={"data": {"attendance": -1}})) as request, patch.object(alt, "get_appointment", new=AsyncMock(return_value=replace(expected, attendance=-1))):
            await alt.mark_no_show(expected)
        self.assertEqual(request.await_args.args, ("POST", f"/locations/{LOCATION}/appointments/10/attendance"))
        self.assertEqual(request.await_args.kwargs, {"json": {"attendance": -1}})

    async def test_timeout_is_journaled_and_blocks_second_post(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(str(Path(directory) / "bot.sqlite3"))
            try:
                alt, expected = Altegio(LOCATION), appointment()
                with patch.object(alt, "prepare_no_show", new=AsyncMock(return_value=expected)), patch.object(alt, "mark_no_show", new=AsyncMock(side_effect=TimeoutError)) as post:
                    first = await execute_no_show(expected, alt, store)
                    second = await execute_no_show(expected, alt, store)
                self.assertIn("не подтверждён", first)
                self.assertIn("повтор запрещён", second)
                self.assertEqual(post.await_count, 1)
                self.assertEqual(store.db.execute("SELECT state FROM executions").fetchone()[0], "needs_review")
            finally:
                store.close()
