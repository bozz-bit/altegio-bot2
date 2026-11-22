import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiogram.types import Message

import bot
from clarifications import MAX_QUESTIONS, questions_for_user
from rules import build_plan
from storage import Store
from test_locations import OWNER, CHAT, FIRST, SECOND, message
from test_rules import SYMBAT, TODAY


class QuestionPresentationTests(unittest.TestCase):
    def test_missing_identity_is_one_question_not_model_plus_code_duplicates(self):
        plan = build_plan(dict(SYMBAT, client=None, time=None,
                               questions=["Как зовут клиента?", "Какое время текущего визита?", "Что означает сумма 2500000?"]), TODAY)
        shown = questions_for_user(plan)
        self.assertEqual(len(shown), 2)
        self.assertIn("имя клиента и время", shown[0])
        self.assertIn("2500000", shown[1])
        self.assertFalse(plan.steps)

    def test_display_limit_does_not_remove_blockers_or_create_steps(self):
        plan = build_plan(dict(SYMBAT, questions=[f"Что означает сумма {i}?" for i in range(7)]), TODAY)
        original = copy.deepcopy(plan)
        self.assertEqual(len(questions_for_user(plan)), MAX_QUESTIONS)
        self.assertEqual(plan, original)
        self.assertFalse(plan.steps)

    def test_exact_question_duplicates_are_collapsed(self):
        plan = build_plan(dict(SYMBAT, questions=["Чем оплачен залог?", "  Чем оплачен залог? ", "ЧЕМ ОПЛАЧЕН ЗАЛОГ."]), TODAY)
        self.assertEqual(len(questions_for_user(plan)), 1)


class DialogueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "bot.sqlite3")
        self.store = Store(self.path)
        self.store.set_location(OWNER, CHAT, FIRST)
        self.patches = [patch.object(bot, "store", self.store), patch.object(bot, "ALLOWED", {OWNER}),
                        patch.object(bot, "match_report", new=AsyncMock(return_value=None)),
                        patch.object(bot, "prepare_plan", new=AsyncMock(return_value=[])),
                        patch.object(bot, "locks", {}), patch.object(bot, "local_day", return_value=TODAY),
                        patch.object(Message, "answer", new=AsyncMock())]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.store.close()
        self.tmp.cleanup()

    async def ask_initial(self):
        m = message().model_copy(update={"text": "По абонементу / 31 января 09:00"})
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=dict(SYMBAT, client=None, time=None))):
            await bot.handle_report(m)
        return m

    async def test_general_answer_is_saved_and_used_on_next_report(self):
        from test_learning import ANSWER, HISTORY, NOTE
        self.store.save_draft(OWNER, CHAT, FIRST, HISTORY, TODAY)
        parsed = dict(SYMBAT, learning_notes=[NOTE])
        with patch.object(bot, 'parse_report', new=AsyncMock(return_value=parsed)) as parse:
            await bot.handle_report(message().model_copy(update={'text': ANSWER}))
            self.assertEqual(parse.await_count, 1)
        self.assertEqual(len(self.store.memories(OWNER, FIRST)), 1)
        await bot.new_report(message())
        self.store.set_location(OWNER, CHAT, SECOND)
        with patch.object(bot, 'parse_report', new=AsyncMock(return_value=SYMBAT)) as parse:
            await bot.handle_report(message())
            self.assertEqual(parse.await_args.kwargs['memories'][0]['rule'], NOTE['rule'])

    async def test_new_membership_does_not_offer_ordinary_visit_confirmation(self):
        with patch.object(bot, 'parse_report', new=AsyncMock(return_value=dict(SYMBAT, membership_purchase=True))), \
             patch.object(bot, 'execute', new=AsyncMock()) as run:
            await bot.handle_report(message())
        run.assert_not_awaited()
        bot.prepare_plan.assert_not_awaited()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM plans').fetchone()[0], 0)
        self.assertTrue(any('Укажите полученную' in str(call) for call in Message.answer.await_args_list))

    async def test_price_list_uses_selected_branch_without_parsing_report(self):
        from unittest.mock import AsyncMock
        with patch('membership_purchase.catalog', new=AsyncMock(return_value=[{'title': 'Комплекс 6 х9', 'cost': 7421400}])) as catalog, \
             patch.object(bot, 'parse_report', new=AsyncMock()) as parse:
            await bot.prices_command(message().model_copy(update={'text': '/prices 6'}))
        self.assertEqual(catalog.await_args.args[0].location_id, FIRST)
        parse.assert_not_awaited()
        self.assertTrue(any('7 421 400' in str(call) for call in Message.answer.await_args_list))

    async def test_loyalty_command_reads_backend_without_model_or_execution(self):
        from dataclasses import asdict
        from altegio import Appointment
        selected = Appointment(id=1, client_id=2, client_name='Клиент', phone='', team_member_id=3,
                               service_id=4, service_title='Услуга', location_id=FIRST,
                               starts_at='2026-11-21T10:00:00', attendance=2)
        self.store.select_appointment(OWNER, CHAT, FIRST, asdict(selected))
        with patch.object(bot, 'parse_report', new=AsyncMock()) as parse, \
             patch.object(bot, 'read_loyalty', new=AsyncMock(return_value='Остаток сертификата: 200000')) as read, \
             patch.object(bot, 'execute', new=AsyncMock()) as run:
            await bot.handle_report(message().model_copy(update={'text': 'Посмотри в лояльности клиента'}))
        read.assert_awaited_once()
        parse.assert_not_awaited()
        run.assert_not_awaited()

    async def test_short_answer_completes_original_report_without_execution(self):
        first = await self.ask_initial()
        history = self.store.get_draft(OWNER, CHAT, FIRST, TODAY)
        self.assertEqual(history[0]["content"], first.text)
        self.assertEqual([m["role"] for m in history], ["user", "assistant"])
        answer = message().model_copy(update={"text": "Сымбат 09:00"})
        with patch.object(bot, "parse_report", new=AsyncMock(return_value=SYMBAT)) as parse, patch.object(bot, "execute", new=AsyncMock()) as run:
            await bot.handle_report(answer)
            self.assertEqual(parse.await_args.args[0], answer.text)
            self.assertEqual(parse.await_args.kwargs["history"], history)
            run.assert_not_awaited()
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, FIRST, TODAY))
        plan = json.loads(self.store.db.execute("SELECT body FROM plans").fetchone()[0])
        self.assertEqual(plan["client"], "Сымбат")
        self.assertEqual(plan["location_id"], FIRST)

    async def test_draft_survives_restart(self):
        await self.ask_initial()
        original = self.store.get_draft(OWNER, CHAT, FIRST, TODAY)
        self.store.close()
        self.store = Store(self.path)
        bot.store = self.store
        self.assertEqual(self.store.get_draft(OWNER, CHAT, FIRST, TODAY), original)

    async def test_new_report_clears_context_and_pending_confirmation(self):
        await self.ask_initial()
        key = self.store.put(OWNER, CHAT, "old", build_plan(SYMBAT, TODAY), TODAY)
        await bot.new_report(message())
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, FIRST, TODAY))
        self.assertIsNone(self.store.claim(key, OWNER, CHAT, "ok", TODAY))

    async def test_location_change_clears_context(self):
        await self.ask_initial()
        self.store.set_location(OWNER, CHAT, SECOND)
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, FIRST, TODAY))
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, SECOND, TODAY))

    async def test_context_is_scoped_and_expires(self):
        await self.ask_initial()
        self.assertIsNone(self.store.get_draft(OWNER + 1, CHAT, FIRST, TODAY))
        self.assertIsNone(self.store.get_draft(OWNER, CHAT + 1, FIRST, TODAY))
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, SECOND, TODAY))
        history = self.store.get_draft(OWNER, CHAT, FIRST, TODAY)
        self.store.save_draft(OWNER, CHAT, FIRST, history, TODAY, ttl=-1)
        self.assertIsNone(self.store.get_draft(OWNER, CHAT, FIRST, TODAY))

    async def test_parser_failure_keeps_previous_context_for_retry(self):
        await self.ask_initial()
        history = self.store.get_draft(OWNER, CHAT, FIRST, TODAY)
        with patch.object(bot, "parse_report", new=AsyncMock(side_effect=RuntimeError("network"))):
            await bot.handle_report(message().model_copy(update={"text": "Сымбат 09:00"}))
        self.assertEqual(self.store.get_draft(OWNER, CHAT, FIRST, TODAY), history)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM plans").fetchone())

    async def test_ai_outage_preserves_report_and_never_starts_altegio_execution(self):
        from ai_fallback import AIUnavailable
        text = 'Новый отчёт, который пока не разобран'
        with patch.object(bot, 'parse_report', new=AsyncMock(side_effect=AIUnavailable('ИИ временно недоступны'))), \
             patch.object(bot, 'execute', new=AsyncMock()) as execute:
            await bot.handle_report(message().model_copy(update={'text': text}))
        saved = self.store.get_draft(OWNER, CHAT, FIRST, TODAY)
        self.assertEqual(saved[0], {'role': 'user', 'content': text})
        self.assertEqual(saved[-1]['role'], 'assistant')
        self.assertFalse(self.store.db.execute('SELECT 1 FROM plans').fetchone())
        bot.prepare_plan.assert_not_awaited()
        execute.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
