import copy
import tempfile
import unittest
from dataclasses import replace
from dataclasses import asdict
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram.types import Message

import bot
from appointment_menu import keyboard
from storage import Store
from test_altegio import appointment
from test_locations import OWNER, CHAT, FIRST, SECOND, callback, message
from test_rules import SYMBAT, TODAY
from visit_flow import bind_report, is_no_show_command


class BindingTests(unittest.TestCase):
    def test_free_zone_description_keeps_note_and_uses_selected_complex_at_exact_price(self):
        selected = replace(appointment(), services=[{'id': 40, 'name': 'Комплекс 2', 'price': 702000}])
        report = dict(SYMBAT, membership_visit=False, promo=False,
                      main_services=[{'name': 'Ноги и руки полностью', 'price': 702000}])
        result = bind_report(report, selected)
        self.assertEqual(result['main_services'], [{'name': 'Комплекс 2', 'price': 702000}])
        self.assertEqual(result['service_description'], 'Ноги и руки полностью')
        self.assertEqual(report['main_services'][0]['name'], 'Ноги и руки полностью')

    def test_zone_description_never_hides_wrong_price_explicit_service_or_multiple_items(self):
        selected = replace(appointment(), services=[{'id': 40, 'name': 'Комплекс 2', 'price': 702000}])
        for services in ([{'name': 'Ноги и руки полностью', 'price': 702001}],
                         [{'name': 'Комплекс 1', 'price': 702000}],
                         [{'name': 'Отбеливание', 'price': 702000}],
                         [{'name': 'Ноги и руки не полностью', 'price': 702000}],
                         [{'name': 'Ноги', 'price': 400000}, {'name': 'Руки', 'price': 302000}]):
            with self.subTest(services=services):
                result = bind_report(dict(SYMBAT, membership_visit=False, main_services=services), selected)
                self.assertEqual(result['main_services'], services)
                self.assertFalse(result.get('service_description'))

    def test_single_promo_alias_uses_real_service_but_rejects_other_service_or_price(self):
        selected = replace(appointment(), services=[{'id': 40, 'name': 'Акция Все тело без ограничений за 650000 сум', 'price': 650000}])
        report = dict(SYMBAT, time=None, client=None, membership_visit=False, promo=True,
                      main_services=[{'name': 'По акции всё тело', 'price': 650000}],
                      questions=['Во сколько был текущий визит?', 'Что означает дополнительная сумма?'])
        result = bind_report(report, selected)
        self.assertEqual(result['main_services'][0]['name'], selected.services[0]['name'])
        self.assertEqual(result['questions'], ['Что означает дополнительная сумма?'])
        for service in ({'name': 'По акции отбеливание', 'price': 650000}, {'name': 'По акции всё тело', 'price': 650}):
            with self.subTest(service=service):
                self.assertEqual(bind_report(dict(report, main_services=[service]), selected)['main_services'], [service])

    def test_no_show_requires_explicit_command_not_missing_report(self):
        for text in ("не пришёл", "не пришла", "поставить не пришёл", "ставить не пришел", "Отметь неявка"):
            self.assertTrue(is_no_show_command(text), text)
        for text in ("нет отчёта", "неизвестно", "По абонементу"):
            self.assertFalse(is_no_show_command(text), text)

    def test_selected_record_supplies_missing_identity_date_and_service(self):
        selected = appointment()
        result = bind_report(dict(SYMBAT, client=None, time=None, membership_visit=False, main_services=[]), selected)
        self.assertEqual(result["client"], selected.client_name)
        self.assertEqual(result["time"], "09:00")
        self.assertEqual(result["report_date"], {"day": 2, "month": 1, "year": 2020})
        self.assertEqual(result["main_services"], [{"name": "ЛЭ Комплекс 1", "price": 100000}])

    def test_contradictions_are_questions_not_silent_replacement(self):
        result = bind_report(dict(SYMBAT, client="Другой клиент", time="15:00"), appointment())
        self.assertGreaterEqual(len(result["questions"]), 2)
        self.assertEqual(result["client"], "Другой клиент")

    def test_membership_does_not_gain_monetary_services(self):
        result = bind_report(dict(SYMBAT, client=None, time=None), appointment())
        self.assertEqual(result["main_services"], [])


class VisitMenuTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "bot.sqlite3"))
        self.store.set_location(OWNER, CHAT, FIRST)
        self.patches = [patch.object(bot, "store", self.store), patch.object(bot, "ALLOWED", {OWNER}),
                        patch.object(bot.Altegio, "working_masters", new=AsyncMock(return_value={30: "Мастер"})),
                        patch.object(bot, "locks", {}), patch.object(bot, "local_day", return_value=TODAY),
                        patch.object(Message, "answer", new=AsyncMock()),
                        patch.object(Message, "edit_reply_markup", new=AsyncMock())]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.store.close()
        self.tmp.cleanup()

    async def test_menu_has_bounded_callback_data_and_disambiguates_time(self):
        rows = [asdict(appointment())]
        for row in keyboard(rows, "a" * 32).inline_keyboard:
            for button in row:
                self.assertLessEqual(len(button.callback_data.encode()), 64)
        self.assertIn("09:00", keyboard(rows, "a" * 32).inline_keyboard[0][0].text)

    async def test_menu_selection_reads_fresh_record_then_freezes_its_id(self):
        selected = appointment()
        key = self.store.put_context(OWNER, CHAT, FIRST, "menu", {"day": "2020-01-02", "appointments": [asdict(selected)]})
        with patch.object(bot.Altegio, "get_appointment", new=AsyncMock(return_value=selected)):
            await bot.on_appointment(callback(f"select:{key}:0"))
        self.assertEqual(self.store.get_selected_appointment(OWNER, CHAT, FIRST)["id"], selected.id)

    async def test_menu_uses_confirmed_working_columns_filter(self):
        with patch.object(bot.Altegio, "list_confirmed_appointments", new=AsyncMock(return_value=[appointment()])) as read, patch.object(bot.Altegio, "list_appointments", new=AsyncMock(side_effect=AssertionError("Обход фильтра"))):
            await bot.show_appointments(message(), OWNER, TODAY)
        read.assert_awaited_once_with(TODAY)
        self.assertIn("Подтверждённые записи", Message.answer.await_args.args[0])

    async def test_other_owner_or_branch_cannot_use_menu(self):
        key = self.store.put_context(OWNER + 1, CHAT, FIRST, "menu", {"day": "2020-01-02", "appointments": [asdict(appointment())]})
        with patch.object(bot.Altegio, "get_appointment", new=AsyncMock()) as read:
            await bot.on_appointment(callback(f"select:{key}:0"))
            read.assert_not_awaited()
        self.assertIsNone(self.store.get_selected_appointment(OWNER, CHAT, FIRST))

    async def test_no_report_does_not_infer_no_show(self):
        selected = appointment()
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(selected))
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=dict(SYMBAT, client=None, time=None))) as parse, patch.object(bot, "execute_no_show", new=AsyncMock()) as write:
            await bot.handle_report(message().model_copy(update={"text": "нет отчёта"}))
            parse.assert_not_awaited()
            write.assert_not_awaited()

    async def test_explicit_no_show_offers_confirmation_without_ai_or_write(self):
        selected = appointment()
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(selected))
        with patch.object(bot.Altegio, "prepare_no_show", new=AsyncMock(return_value=selected)), patch.object(bot, "parse_report", new=AsyncMock()) as parse, patch.object(bot, "execute_no_show", new=AsyncMock()) as write:
            await bot.handle_report(message().model_copy(update={"text": "не пришёл"}))
            parse.assert_not_awaited()
            write.assert_not_awaited()
        self.assertTrue(self.store.db.execute("SELECT 1 FROM contexts WHERE kind='no_show' AND state='open'").fetchone())

    async def test_no_show_confirmation_is_single_use_and_without_ai(self):
        selected = appointment()
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(selected))
        key = self.store.put_context(OWNER, CHAT, FIRST, "no_show", {"appointment": asdict(selected)})
        with patch.object(bot, "execute_no_show", new=AsyncMock(return_value="✅ OK")) as write, patch.object(bot, "parse_report", new=AsyncMock()) as parse:
            await bot.on_appointment(callback(f"absok:{key}"))
            await bot.on_appointment(callback(f"absok:{key}"))
            self.assertEqual(write.await_count, 1)
            parse.assert_not_awaited()

    async def test_new_report_or_branch_switch_cancels_old_selection(self):
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(appointment()))
        key = self.store.put_context(OWNER, CHAT, FIRST, "no_show", {"appointment": asdict(appointment())})
        self.store.set_location(OWNER, CHAT, SECOND)
        self.assertIsNone(self.store.get_selected_appointment(OWNER, CHAT, FIRST))
        self.assertIsNone(self.store.context(key, OWNER, CHAT, SECOND, "no_show", claim=True))
