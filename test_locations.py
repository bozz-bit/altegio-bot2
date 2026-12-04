"""Выбор филиала, изоляция планов и проверка Telegram-обработчиков без сети."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.types import Chat, Message, User

import bot
from altegio import Altegio
from executor import execute
from locations import LOCATIONS, PAGE_COUNT
from rules import build_plan
from storage import Store
from test_executor import FakeAltegio
from test_rules import SYMBAT, TODAY

OWNER, CHAT = 12345, 12345
FIRST, SECOND = 1309808, 783399


def message():
    return Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=CHAT, type="private"),
                   from_user=User(id=OWNER, is_bot=False, first_name="Тест"), text="Отчёт")


def callback(data):
    return SimpleNamespace(data=data, from_user=User(id=OWNER, is_bot=False, first_name="Тест"),
                           message=message(), answer=AsyncMock())


class LocationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "bot.sqlite3")
        self.store = Store(self.path)
        self.patches = [patch.object(bot, "store", self.store), patch.object(bot, "ALLOWED", {OWNER}),
                        patch.object(bot, "match_report", new=AsyncMock(return_value=None)),
                        patch.object(bot, "prepare_plan", new=AsyncMock(return_value=[])),
                        patch.object(bot, "locks", {}), patch.object(Message, "answer", new=AsyncMock()),
                        patch.object(Message, "edit_text", new=AsyncMock()),
                        patch.object(Message, "edit_reply_markup", new=AsyncMock())]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.store.close()
        self.tmp.cleanup()

    async def test_pages_cover_exactly_the_catalog_and_bind_owner_chat(self):
        seen = []
        for page in range(PAGE_COUNT):
            for row in bot.locations_keyboard(OWNER, CHAT, page).inline_keyboard:
                for button in row:
                    self.assertLessEqual(len(button.callback_data.encode()), 64)
                    action, owner, chat, value = button.callback_data.split(":")
                    self.assertEqual((int(owner), int(chat)), (OWNER, CHAT))
                    if action == "branch":
                        seen.append(int(value))
        self.assertEqual(set(seen), set(LOCATIONS))
        self.assertEqual(len(seen), len(LOCATIONS))

    async def test_report_before_selection_does_not_call_ai(self):
        with patch.object(bot, "parse_report", new=AsyncMock()) as parse:
            await bot.handle_report(message())
            parse.assert_not_awaited()
        self.assertIn("Сначала выберите филиал", Message.answer.call_args_list[0].args[0])

    async def test_saved_branch_start_does_not_reopen_selection(self):
        self.store.set_location(OWNER, CHAT, FIRST)
        with patch.object(bot, "show_locations", new=AsyncMock()) as menu:
            await bot.start(message())
        menu.assert_not_awaited()
        Message.answer.assert_awaited_once()
        self.assertIn("Пришлите отчёт с именем", Message.answer.await_args.args[0])

    async def test_first_start_still_offers_branch_selection(self):
        with patch.object(bot, "show_locations", new=AsyncMock()) as menu:
            await bot.start(message())
        menu.assert_awaited_once()

    async def test_all_branches_are_visible_and_selected_is_first(self):
        self.store.set_location(OWNER, CHAT, SECOND)
        rows = bot.locations_keyboard(OWNER, CHAT).inline_keyboard
        buttons = [button for row in rows for button in row]
        self.assertEqual(len(buttons), len(LOCATIONS))
        self.assertTrue(all(button.callback_data.startswith("branch:") for button in buttons))
        self.assertEqual(buttons[0].callback_data, f"branch:{OWNER}:{CHAT}:{SECOND}")
        self.assertNotIn("Страница", bot.locations_prompt(OWNER, CHAT))

    async def test_selection_saved_and_changes_cancel_pending_plans(self):
        self.store.set_location(OWNER, CHAT, FIRST)
        key = self.store.put(OWNER, CHAT, "отчёт", build_plan(SYMBAT, TODAY, FIRST), TODAY)
        await bot.on_location(callback(f"branch:{OWNER}:{CHAT}:{SECOND}"))
        self.assertEqual(self.store.get_location(OWNER, CHAT), SECOND)
        self.assertIsNone(self.store.claim(key, OWNER, CHAT, "ok", TODAY))
        self.store.close()
        self.store = Store(self.path)
        bot.store = self.store
        self.assertEqual(self.store.get_location(OWNER, CHAT), SECOND)

    async def test_other_users_and_chats_cannot_use_selection_menu(self):
        for data in (f"branch:999:{CHAT}:{FIRST}", f"branch:{OWNER}:999:{FIRST}",
                     f"branch:{OWNER}:{CHAT}:99999999", "branch:bad", f"branches:{OWNER}:{CHAT}:999"):
            with self.subTest(data=data):
                c = callback(data)
                await bot.on_location(c)
                self.assertIsNone(self.store.get_location(OWNER, CHAT))

    async def test_locations_are_per_user_and_chat(self):
        self.store.set_location(OWNER, CHAT, FIRST)
        self.assertIsNone(self.store.get_location(OWNER + 1, CHAT))
        self.assertIsNone(self.store.get_location(OWNER, CHAT + 1))

    async def test_same_selection_keeps_pending_plan(self):
        self.store.set_location(OWNER, CHAT, FIRST)
        key = self.store.put(OWNER, CHAT, "отчёт", build_plan(SYMBAT, TODAY, FIRST), TODAY)
        self.store.set_location(OWNER, CHAT, FIRST)
        self.assertIsNotNone(self.store.claim(key, OWNER, CHAT, "ok", TODAY))

    async def test_plan_freezes_selected_location_and_shows_it(self):
        self.store.set_location(OWNER, CHAT, SECOND)
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=copy.deepcopy(SYMBAT))), patch.object(bot, "local_day", return_value=TODAY):
            await bot.handle_report(message())
        row = self.store.db.execute("SELECT body FROM plans").fetchone()
        self.assertEqual(json.loads(row[0])["location_id"], SECOND)
        self.assertIn(bot.short_title(SECOND), Message.answer.call_args.args[0])

    async def test_confirm_uses_plan_location_for_adapter(self):
        self.store.set_location(OWNER, CHAT, SECOND)
        plan = build_plan(SYMBAT, TODAY, SECOND)
        key = self.store.put(OWNER, CHAT, "отчёт", plan, TODAY)
        adapter = object()
        with patch.object(bot, "local_day", return_value=TODAY), patch.object(bot, "Altegio", return_value=adapter) as constructor, patch.object(bot, "execute", new=AsyncMock(return_value="OK")) as run:
            await bot.on_button(callback(f"ok:{key}"))
        constructor.assert_called_once_with(location_id=SECOND)
        self.assertEqual(run.await_args.args[0].location_id, SECOND)
        self.assertIs(run.await_args.args[1], adapter)

    async def test_wrong_adapter_and_legacy_plan_never_reach_api(self):
        alt = FakeAltegio()
        for plan in (build_plan(SYMBAT, TODAY, SECOND), build_plan(SYMBAT, TODAY)):
            if plan.location_id == FIRST:
                plan.location_id = None
            result = await execute(plan, alt, self.store)
            self.assertIn("Филиал", result)
            self.assertEqual(alt.calls, [])

    async def test_same_report_is_independent_between_locations(self):
        key = self.store.put(OWNER, CHAT, "отчёт", build_plan(SYMBAT, TODAY, FIRST), TODAY)
        self.assertIsNotNone(self.store.claim(key, OWNER, CHAT, "ok", TODAY))
        self.assertTrue(self.store.put(OWNER, CHAT, "отчёт", build_plan(SYMBAT, TODAY, SECOND), TODAY))
        with self.assertRaises(ValueError):
            self.store.put(OWNER, CHAT, "отчёт", build_plan(SYMBAT, TODAY, FIRST), TODAY)

    async def test_execution_guard_distinguishes_location_for_same_appointment(self):
        self.assertTrue(self.store.begin_execution(FIRST, 10))
        self.assertFalse(self.store.begin_execution(FIRST, 10))
        self.assertTrue(self.store.begin_execution(SECOND, 10))

    async def test_adapter_and_rules_reject_invalid_location(self):
        for value in (0, -1, True, "1309808"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Altegio(location_id=value)
                self.assertTrue(build_plan(SYMBAT, TODAY, value).questions)


if __name__ == "__main__":
    unittest.main()
