import itertools
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram import Dispatcher
from aiogram.types import Message

from clarification_menu import PAGE_SIZE, pending_page,client_label
from locations import LOCATIONS, short_title
from storage import Store
import test_auto_closing as fixtures
from test_locations import OWNER, FIRST, message, callback
from test_rules import TODAY
from watch_menu import register_watch


class ClarificationInboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f=fixtures.AutomaticClosingTests()
        await self.f.asyncSetUp()
        self.engine=self.f.engine
        self.sequence=itertools.count(500)
        self.f.bot.send_message.side_effect=lambda *a,**kw:SimpleNamespace(message_id=next(self.sequence))
        self.answer_patch=patch.object(Message,'answer',new=AsyncMock())
        self.edit_patch=patch.object(Message,'edit_text',new=AsyncMock())
        self.answer_patch.start()
        self.edit_patch.start()
        self.handlers=register_watch(Dispatcher(),lambda:self.f.store,lambda user:user.id==OWNER,
            LOCATIONS,short_title,{},lambda:TODAY,fixtures.TZ,AsyncMock(),lambda:self.engine)

    async def asyncTearDown(self):
        self.edit_patch.stop()
        self.answer_patch.stop()
        await self.f.asyncTearDown()

    def add(self,name='Клиентка',question='Какой способ оплаты?',*,source=None):
        key=self.engine.queue.add(str(next(self.sequence)),OWNER,OWNER,FIRST,source or f'{name}\nДата 2.11\nПо абонементу',TODAY)
        case=self.engine.queue.case(key)
        self.engine.question(case,[{'role':'user','content':case['next_text']}],question)
        return key

    async def reply(self,text,mid=None):
        updates={'text':text}
        if mid is not None:
            updates['reply_to_message']=message().model_copy(update={'message_id':mid})
        return await self.engine.route(message().model_copy(update=updates))

    def test_client_labels_do_not_turn_fields_or_master_into_client_names(self):
        for text,expected in [('Имя -. Наталья Анатольевна\nПредоплата -','Наталья Анатольевна'),
                              ('Имя - Айназ\nПредоплата','Айназ'),
                              ('14:00 Мадина\nМАСТЕР НАРГИЗА','Мадина'),
                              ('14:30 Мехринигор (доделка)\nЗона M\nИтоги - 0','Мехринигор'),
                              ('10:00 Мухаййо по АБ №L(1) Отбеливание\nВся сумма оплачена','Мухаййо'),
                              ('Клиент: 12:30 Нафиса','Нафиса'),('Клиентка','Клиентка')]:
            with self.subTest(text=text):
                self.assertEqual(client_label({'id':1,'history':'[]','next_text':text}),expected)

    async def test_skip_reply_archives_the_selected_report_without_ai_or_money(self):
        key=self.add();await self.engine.show_question(OWNER,OWNER,key,select=True)
        self.assertTrue(await self.reply('Пропусти'))
        self.assertEqual(self.engine.queue.case(key)['state'],'archived')
        self.f.parser.assert_not_awaited();self.f.execute.assert_not_awaited()
        self.engine.queue.restore_inbox(OWNER)
        self.assertEqual(self.engine.queue.case(key)['state'],'needs_answer')

    async def test_inbox_lists_every_pending_report_across_pages_and_no_ai_or_altegio_calls(self):
        keys=[self.add(f'Клиентка',f'Вопрос {i}') for i in range(PAGE_SIZE+3)]
        await self.handlers['inbox'](message())
        first=Message.answer.await_args.kwargs['reply_markup']
        callbacks=[b.callback_data for row in first.inline_keyboard for b in row]
        self.assertEqual(len([s for s in callbacks if s.startswith('watch:case:')]),PAGE_SIZE)
        await self.handlers['callback'](callback('watch:pending:1'))
        second=Message.edit_text.await_args.kwargs['reply_markup']
        callbacks2=[b.callback_data for row in second.inline_keyboard for b in row]
        visible={int(s.rsplit(':',1)[1]) for s in callbacks+callbacks2 if s.startswith('watch:case:')}
        self.assertEqual(visible,set(keys))
        self.assertIn(f'из {len(keys)}',Message.edit_text.await_args.args[0])
        self.f.parser.assert_not_awaited()
        self.f.prepare.assert_not_awaited()
        self.f.execute.assert_not_awaited()

    async def test_delete_day_button_asks_confirmation_then_removes_reports_permanently(self):
        key=self.add();later=self.add();self.engine.queue.update(later,state='queued',day='2026-11-04')
        day=self.engine.queue.case(key)['day']
        await self.handlers['inbox'](message())
        buttons=[b for row in Message.answer.await_args.kwargs['reply_markup'].inline_keyboard for b in row]
        self.assertIn(f'watch:delask:{day}',[b.callback_data for b in buttons])
        await self.handlers['callback'](callback(f'watch:delask:{day}'))
        asked=Message.answer.await_args
        self.assertIn('НАВСЕГДА',asked.args[0])
        confirm=[b.callback_data for row in asked.kwargs['reply_markup'].inline_keyboard for b in row]
        self.assertEqual(confirm,[f'watch:delyes:{day}','watch:inbox'])
        self.assertIsNotNone(self.engine.queue.case(key))  # пока без подтверждения ничего не удалено
        await self.handlers['callback'](callback(f'watch:delyes:{day}'))
        self.assertIsNone(self.engine.queue.case(key))
        self.assertIsNotNone(self.engine.queue.case(later))
        self.assertEqual(self.engine.queue.restore_inbox(OWNER),0)
        self.f.parser.assert_not_awaited();self.f.execute.assert_not_awaited()

    async def test_delete_day_rejects_bad_date(self):
        key=self.add()
        await self.handlers['callback'](callback('watch:delyes:не-дата'))
        self.assertIsNotNone(self.engine.queue.case(key))

    async def test_status_does_not_mix_dates_or_call_queued_reports_active_operations(self):
        queued=self.add();self.engine.queue.update(queued,state='queued')
        active=self.add();self.engine.queue.update(active,state='reading')
        done=self.add();self.engine.queue.update(done,state='done')
        previous=self.add();self.engine.queue.update(previous,state='done',day='2026-11-01')
        self.engine.queue.days.hand_over(OWNER,'2026-11-01',0)
        later=self.add();self.engine.queue.update(later,state='queued',day='2026-11-04')
        await self.handlers['inbox'](message())
        text=Message.answer.await_args.args[0]
        self.assertIn('Текущая дата: 02.11.2026',text)
        self.assertIn('Готово отчётов: 1.',text)
        self.assertIn('В очереди: 1. Выполняются сейчас: 1.',text)
        self.assertIn('На следующие даты в очереди: 1.',text)
        self.assertNotIn('В работе:',text)
        self.f.parser.assert_not_awaited();self.f.execute.assert_not_awaited()

    async def test_selection_changes_only_active_question_and_routes_report_like_answer(self):
        a,b=self.add('Алина'),self.add('Гуля')
        before=self.engine.queue.case(a)['history']
        await self.handlers['callback'](callback(f'watch:case:{a}'))
        await self.handlers['callback'](callback(f'watch:case:{b}'))
        self.assertEqual(self.engine.queue.case(a)['state'],'needs_answer')
        self.assertEqual(self.engine.queue.case(b)['state'],'waiting')
        await self.reply('Наличные 100000\nПеревод 200000')
        self.assertEqual(self.engine.queue.case(b)['state'],'queued')
        self.assertEqual(self.engine.queue.case(b)['next_text'],'Наличные 100000\nПеревод 200000')
        self.assertEqual(self.engine.queue.case(a)['history'],before)
        self.assertEqual(self.engine.queue.case(a)['state'],'needs_answer')
        self.f.parser.assert_not_awaited()

    async def test_reply_to_older_card_of_same_report_still_works(self):
        key=self.add()
        await self.engine.show_question(OWNER,OWNER,key)
        first=self.engine.queue.case(key)['question_message']
        await self.engine.show_question(OWNER,OWNER,key)
        self.assertNotEqual(self.engine.queue.case(key)['question_message'],first)
        self.assertTrue(await self.reply('Наличными',first))
        self.assertEqual(self.engine.queue.case(key)['state'],'queued')

    async def test_explicit_reply_to_other_report_overrides_current_selection_without_mixing(self):
        a,b=self.add('Алина'),self.add('Гуля')
        await self.engine.show_question(OWNER,OWNER,a)
        old=self.engine.queue.case(a)['question_message']
        await self.engine.show_question(OWNER,OWNER,b)
        await self.reply('Переводом',old)
        self.assertEqual(self.engine.queue.case(a)['state'],'queued')
        self.assertEqual(self.engine.queue.case(b)['state'],'waiting')
        self.assertNotEqual(self.engine.queue.case(b)['next_text'],'Переводом')

    async def test_selection_and_prompt_binding_survive_restart(self):
        a,b=self.add('Алина'),self.add('Гуля')
        await self.engine.show_question(OWNER,OWNER,b)
        self.f.store.close()
        self.f.store=Store(self.f.path)
        self.engine=self.f.make_engine()
        await self.reply('Наличными')
        self.assertEqual(self.engine.queue.case(b)['state'],'queued')
        self.assertEqual(self.engine.queue.case(a)['state'],'needs_answer')

    async def test_stale_question_revision_cannot_enqueue_again(self):
        key=self.add()
        await self.engine.show_question(OWNER,OWNER,key)
        mid=self.engine.queue.case(key)['question_message']
        await self.reply('Наличными',mid)
        case=self.engine.queue.case(key)
        history=json.loads(case['history'])+[{'role':'user','content':'Наличными'}]
        self.engine.question(case,history,'Теперь уточните сумму.')
        await self.reply('200000',mid)
        self.assertEqual(self.engine.queue.case(key)['state'],'needs_answer')
        self.assertEqual(self.engine.queue.case(key)['next_text'],'Наличными')

    async def test_other_owner_and_closed_or_blocked_cases_cannot_be_requeued(self):
        key=self.add('Чужая')
        self.engine.owners.add(OWNER+1)
        await self.engine.show_question(OWNER+1,OWNER+1,key)
        self.assertNotIn('Чужая',str(self.f.bot.send_message.await_args_list))
        self.assertEqual(self.engine.queue.case(key)['state'],'needs_answer')
        for state in ('done','blocked','executing'):
            self.engine.queue.update(key,state=state)
            await self.engine.show_question(OWNER,OWNER,key)
            self.assertEqual(self.engine.queue.case(key)['state'],state)
            self.assertIsNone(self.f.store.db.execute('SELECT case_id FROM auto_reply_selection').fetchone())
        self.f.execute.assert_not_awaited()

    async def test_paused_mode_keeps_list_visible_and_saves_answer_without_execution(self):
        key=self.add()
        self.engine.queue.enable(OWNER,False)
        await self.handlers['inbox'](message())
        self.assertIn('приостановлено',Message.answer.await_args.args[0])
        await self.engine.show_question(OWNER,OWNER,key)
        await self.reply('Переводом')
        self.assertEqual(self.engine.queue.case(key)['state'],'queued')
        self.assertIn('приостановлена',Message.answer.await_args.args[0])
        await self.engine.tick()
        self.f.parser.assert_not_awaited()
        self.f.execute.assert_not_awaited()

    async def test_full_report_is_shown_without_900_character_truncation(self):
        source='Клиентка\n'+('Подробное описание\n'*220)+'КОНЕЦ ОТЧЁТА'
        key=self.add(source=source)
        await self.engine.show_question(OWNER,OWNER,key)
        sent=''.join(call.args[1] for call in self.f.bot.send_message.await_args_list)
        self.assertIn(source,sent)
        self.assertIn('КОНЕЦ ОТЧЁТА',sent)
        self.assertTrue(all(len(call.args[1])<=3500 for call in self.f.bot.send_message.await_args_list))

    async def test_new_report_clears_selection_and_does_not_overwrite_pending_answer(self):
        key=self.add()
        await self.engine.show_question(OWNER,OWNER,key)
        self.engine.queue.expect_new(OWNER)
        await self.reply('Сымбат\nПо абонементу\nСлед визит 31.01')
        self.assertEqual(self.engine.queue.case(key)['state'],'waiting')
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM auto_cases').fetchone()[0],2)

    async def test_only_selected_case_is_processed_after_answer(self):
        a,b=self.add('Первый'),self.add('Сымбат')
        await self.engine.show_question(OWNER,OWNER,b)
        await self.reply('Смысл уточнён')
        await self.engine.tick()
        self.assertEqual(self.engine.queue.case(b)['state'],'done')
        self.assertIn(self.engine.queue.case(a)['state'],('waiting','needs_answer'))
        self.f.execute.assert_awaited_once()

    async def test_no_show_reply_never_changes_a_different_previously_selected_visit(self):
        key=self.add()
        await self.engine.show_question(OWNER,OWNER,key)
        await self.reply('не пришла')
        self.assertEqual(self.engine.queue.case(key)['state'],'waiting')
        self.assertIn('Не пришёл',Message.answer.await_args.args[0])
        self.f.execute.assert_not_awaited()
