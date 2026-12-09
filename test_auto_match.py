"""Автопоиск по имени без выбора клиента и без изменений Altegio."""
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram.types import Message

import bot
from altegio import Altegio, AltegioError
from storage import Store
from test_altegio import appointment
from test_locations import OWNER, CHAT, FIRST, message
from test_rules import SYMBAT, TODAY
from visit_flow import match_report


def client_appointment(**changes):
    return replace(appointment(), client_name="Сымбат Тестовая", starts_at=f"{TODAY.isoformat()}T09:00:00", **changes)


class AutoMatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_name_alone_matches_single_record_and_uses_current_day(self):
        alt, current = Altegio(FIRST), client_appointment()
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock(return_value=[current])) as read:
            found = await match_report(dict(SYMBAT, time=None), alt, TODAY)
        self.assertEqual(found.id, current.id)
        read.assert_awaited_once_with(TODAY)

    async def test_duplicate_name_needs_time_and_does_not_pick_first(self):
        alt = Altegio(FIRST)
        first = client_appointment()
        second = replace(first, id=11, starts_at=f"{TODAY.isoformat()}T12:00:00")
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock(return_value=[first, second])):
            with self.assertRaises(AltegioError):
                await match_report(dict(SYMBAT, time=None), alt, TODAY)
            self.assertEqual((await match_report(dict(SYMBAT, time="12:00"), alt, TODAY)).id, 11)

    async def test_wrong_time_or_unknown_name_does_not_fall_back(self):
        alt = Altegio(FIRST)
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock(return_value=[client_appointment()])):
            self.assertIsNotNone(await match_report(dict(SYMBAT, time="12:00"), alt, TODAY))
            # Altegio keeps only part of the full name: accepted only at the exact booked time.
            self.assertIsNotNone(await match_report(dict(SYMBAT, client="Ивановна Тестовая Сымбат"), alt, TODAY))
            with self.assertRaises(AltegioError):
                await match_report(dict(SYMBAT, client="Ивановна Тестовая Сымбат", time="12:00"), alt, TODAY)
            # A short form of the name is accepted only at the exact booked time.
            self.assertIsNotNone(await match_report(dict(SYMBAT, client="Сымба"), alt, TODAY))
            with self.assertRaises(AltegioError):
                await match_report(dict(SYMBAT, client="Сымба", time="12:00"), alt, TODAY)
            for changes in ({"client": "Сым"}, {"client": "Другой клиент"}):
                with self.subTest(changes=changes), self.assertRaises(AltegioError):
                    await match_report(dict(SYMBAT, **changes), alt, TODAY)

    async def test_report_date_is_used_not_next_visit_date(self):
        alt = Altegio(FIRST)
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock(return_value=[client_appointment()])) as read:
            await match_report(dict(SYMBAT, report_date={"day": 1, "month": 11}), alt, TODAY)
        read.assert_awaited_once_with(date(2026, 11, 1))

    async def test_missing_name_or_invalid_current_date_never_reads_api(self):
        alt = Altegio(FIRST)
        with patch.object(alt, "list_confirmed_appointments", new=AsyncMock()) as read:
            self.assertIsNone(await match_report(dict(SYMBAT, client=None), alt, TODAY))
            for rd in ({"day": 31, "month": 2}, {"day": 3, "month": 11, "year": 2026}):
                with self.assertRaises(AltegioError):
                    await match_report(dict(SYMBAT, report_date=rd), alt, TODAY)
            read.assert_not_awaited()


class AutoMatchBotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "bot.sqlite3"))
        self.store.set_location(OWNER, CHAT, FIRST)
        self.patches = [patch.object(bot, "store", self.store), patch.object(bot, "local_day", return_value=TODAY),
                        patch.object(bot, "prepare_plan", new=AsyncMock(return_value=[])),
                        patch.object(Message, "answer", new=AsyncMock())]
        for mock in self.patches:
            mock.start()

    def tearDown(self):
        for mock in reversed(self.patches):
            mock.stop()
        self.store.close()
        self.tmp.cleanup()

    async def test_report_without_manual_selection_creates_bound_confirmable_plan(self):
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=dict(SYMBAT, time=None))), patch.object(Altegio, "list_confirmed_appointments", new=AsyncMock(return_value=[client_appointment()])) as read, patch.object(bot, "execute", new=AsyncMock()) as write:
            await bot.handle_report(message())
        read.assert_awaited_once_with(TODAY)
        write.assert_not_awaited()
        plan = json.loads(self.store.db.execute("SELECT body FROM plans").fetchone()[0])
        self.assertEqual((plan["appointment_id"], plan["client_id"], plan["time"]), (10, 20, "09:00"))
        self.assertIn("Подтвердить", Message.answer.await_args.kwargs["reply_markup"].inline_keyboard[0][0].text)

    async def test_guest_without_next_date_gets_current_visit_only_confirmation(self):
        current = replace(client_appointment(), client_id=0)
        parsed = dict(SYMBAT, time=None, membership_visit=False, promo=True,
                      main_services=[{'name': 'ЛЭ Комплекс 1', 'price': 100000}],
                      payments=[{'method': 'transfer', 'amount': 100000}], total=100000, next_visit=None)
        with patch.object(bot, 'parse_report', new=AsyncMock(return_value=parsed)), patch.object(Altegio, 'list_confirmed_appointments', new=AsyncMock(return_value=[current])), patch.object(bot, 'execute', new=AsyncMock()) as write:
            await bot.handle_report(message())
        plan = json.loads(self.store.db.execute('SELECT body FROM plans').fetchone()[0])
        self.assertEqual(plan['skip_next_reason'], 'unlinked_client')
        self.assertEqual([s['kind'] for s in plan['steps']], ['pay_account', 'mark_attended'])
        write.assert_not_awaited()

    async def test_no_match_or_api_error_never_produces_executable_plan(self):
        for error in (AltegioError("Не найдено"), AltegioError("API недоступен")):
            with patch.object(bot, "parse_report", new=AsyncMock(return_value=dict(SYMBAT))), patch.object(bot, "match_report", new=AsyncMock(side_effect=error)):
                await bot.handle_report(message())
            self.assertFalse(self.store.db.execute("SELECT 1 FROM plans").fetchone())
            self.assertIsNotNone(self.store.get_draft(OWNER, CHAT, FIRST, TODAY))

    async def test_new_name_is_not_forced_into_previous_client_card(self):
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(replace(client_appointment(), id=11, client_name="Другой клиент")))
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=dict(SYMBAT))) as parse, patch.object(Altegio, "list_confirmed_appointments", new=AsyncMock(return_value=[client_appointment()])):
            await bot.handle_report(message())
        self.assertNotIn("context", parse.await_args.kwargs)
        plan = json.loads(self.store.db.execute("SELECT body FROM plans").fetchone()[0])
        self.assertEqual(plan["appointment_id"], 10)
