import json
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from aiogram.types import Message

from auto_closing import AutoCloser
from ai_fallback import AIUnavailable
from parser_cache import CachedParser
from storage import Store
from test_altegio import appointment
from test_locations import OWNER, FIRST, message
from test_rules import SYMBAT, TODAY

TZ = ZoneInfo('Asia/Qyzylorda')


class AutomaticClosingTests(unittest.IsolatedAsyncioTestCase):
    async def test_ignored_location_never_parses_executes_or_blocks_other_locations(self):
        old=self.add()
        self.engine.queue.inbox.ignore_locations(OWNER,{FIRST})
        await self.engine.process(self.engine.queue.case(old))
        self.parser.assert_not_awaited();self.execute.assert_not_awaited()
        self.assertFalse(self.engine.queue.days.allowed(self.engine.queue.case(old)))
        self.assertIsNone(self.engine.queue.days.current(OWNER))

    async def test_case_of_branch_outside_catalog_does_not_jam_notifications(self):
        # 14.12.2026: hand-closed cases of unconnected branches raised KeyError in notify on every tick.
        outside=self.engine.queue.add('x',OWNER,OWNER,1188295,'Наргиза',TODAY)
        inside=self.add()
        self.engine.queue.update(outside,state='done',result='✅ вручную',notified=0)
        self.engine.queue.update(inside,state='done',result='✅ Закрыт',notified=0)
        await self.engine.notify()
        self.assertEqual(self.bot.send_message.await_count,1)
        self.assertIn('отчёт №%d'%inside,self.bot.send_message.await_args.args[1])
        self.assertEqual(self.engine.queue.case(outside)['notified'],1)

    async def test_touch_up_visit_is_flagged_to_the_owner(self):
        # Owner 15.12.2026: every visit with a доделка is shown as such.
        key=self.engine.queue.add('dod',OWNER,OWNER,FIRST,'Умида 19:40\nДоделка лица',TODAY)
        self.engine.queue.update(key,state='done',result='✅ Закрыт',notified=0)
        await self.engine.notify()
        self.assertIn('🔧 Визит с доделкой.',self.bot.send_message.await_args.args[1])

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / 'db')
        self.store = Store(self.path)
        self.store.set_location(OWNER, OWNER, FIRST)
        self.bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=100)))
        self.appt = replace(appointment(), client_name='Сымбат', starts_at=f'{TODAY}T09:00:00', location_id=FIRST)
        self.alt = SimpleNamespace(location_id=FIRST,
                                   list_confirmed_appointments=AsyncMock(return_value=[self.appt]),
                                   list_appointments=AsyncMock(return_value=[replace(self.appt, attendance=1)]),
                                   working_masters=AsyncMock(return_value={self.appt.team_member_id:'Мастер'}),
                                   get_appointment=AsyncMock(return_value=replace(self.appt, attendance=1)))
        self.parser = AsyncMock(return_value=dict(SYMBAT))
        self.prepare = AsyncMock(return_value=[])

        async def execute(plan, alt, store, *, before_write):
            if not before_write():
                return 'Остановлено'
            self.assertTrue(store.begin_execution(FIRST, plan.appointment_id))
            store.finish(FIRST, plan.appointment_id, 'done')
            return '✅ Закрыт'
        self.execute = AsyncMock(side_effect=execute)
        self.engine = self.make_engine()
        self.engine.queue.enable(OWNER, True)
        self.engine.last_daily_check = time.time()

    def make_engine(self):
        return AutoCloser(self.store, self.bot, {OWNER}, TZ, parser=self.parser,
                          alt_factory=lambda **kw:self.alt, preparer=self.prepare, executor=self.execute,
                          now=lambda:datetime(2026,11,3,22,tzinfo=TZ))

    def add(self, key='a', text='Сымбат\nПо абонементу\nДата 2.11\nСлед сеанс 31 января 9:00'):
        return self.engine.queue.add(key, OWNER, OWNER, FIRST, text, TODAY)

    async def test_locked_group_scope_blocks_queue_import_and_ai_even_for_stale_case(self):
        inbox=self.engine.queue.inbox
        inbox.bind(OWNER,-10,'Разрешённая',FIRST)
        inbox.bind(OWNER,-20,'Посторонняя',FIRST)
        inbox.enable(OWNER,True)
        with self.store.db:
            self.store.db.execute("INSERT INTO watch_reports(group_id,message_id,owner,location,body,source_date) VALUES(?,?,?,?,?,?)",
                                  (-20,100,OWNER,FIRST,'Сымбат\nПо абонементу\nСлед сеанс 31.01','2026-11-02T05:00:00+00:00'))
        watch=self.store.db.execute('SELECT id FROM watch_reports WHERE group_id=-20').fetchone()[0]
        key=self.engine.queue.add('group:-20:100',OWNER,OWNER,FIRST,'Сымбат\nПо абонементу',TODAY,watch)
        inbox.lock_scope(OWNER,{-10:FIRST})
        # Even a stale enabled flag cannot widen the saved scope.
        with self.store.db:self.store.db.execute('UPDATE watch_groups SET enabled=1 WHERE group_id=-20')
        self.engine.queue.import_reports(TZ,{OWNER})
        self.assertEqual(self.store.db.execute('SELECT state FROM watch_reports WHERE id=?',(watch,)).fetchone()[0],'queued')
        await self.engine.process(self.engine.queue.case(key))
        self.parser.assert_not_awaited()
        self.execute.assert_not_awaited()

    async def test_location_missing_from_catalog_cannot_resume_a_stale_private_case(self):
        key=self.engine.queue.add('retired',OWNER,OWNER,999999,'Клиентка\nПо абонементу',TODAY)
        await self.engine.process(self.engine.queue.case(key))
        self.parser.assert_not_awaited()
        self.execute.assert_not_awaited()
        self.assertNotIn(key,[c['id'] for c in self.engine.queue.days.cases(OWNER)])

    async def test_ai_limit_persists_retry_without_questions_or_repeated_calls(self):
        key=self.add()
        self.parser.side_effect=AIUnavailable('Лимит',retry_after=300)
        await self.engine.tick()
        case=self.engine.queue.case(key)
        self.assertEqual(case['state'],'queued')
        self.assertGreater(case['retry_after'],time.time()+290)
        self.assertEqual(json.loads(case['history']),[])
        self.assertIsNone(case['question'])
        self.execute.assert_not_awaited()
        await self.engine.tick()
        self.parser.assert_awaited_once()
        restarted=self.make_engine()
        restarted.last_daily_check=time.time()
        await restarted.tick()
        self.parser.assert_awaited_once()

    async def asyncTearDown(self):
        self.store.close()
        self.tmp.cleanup()

    async def test_ready_case_executes_once_without_confirmation_and_survives_restart(self):
        key=self.add()
        await self.engine.tick()
        self.assertEqual(self.engine.queue.case(key)['state'],'done')
        self.execute.assert_awaited_once()
        self.assertNotIn('Подтвердить',str(self.bot.send_message.await_args_list))
        self.engine=self.make_engine()
        await self.engine.tick()
        self.execute.assert_awaited_once()
        self.parser.assert_awaited_once()

    async def test_question_persists_and_owner_reply_resumes_without_confirmation(self):
        self.parser.side_effect=[dict(SYMBAT,questions=['Что означает сумма?']),dict(SYMBAT)]
        key=self.add()
        await self.engine.tick()
        self.execute.assert_not_awaited()
        self.assertEqual(self.engine.queue.case(key)['state'],'waiting')
        self.engine=self.make_engine()
        m=message().model_copy(update={'text':'Это только справочная цена','reply_to_message':message().model_copy(update={'message_id':100})})
        with patch.object(Message,'answer',new=AsyncMock()):
            self.assertTrue(await self.engine.route(m))
        await self.engine.tick()
        self.assertEqual(self.engine.queue.case(key)['state'],'done')
        self.assertIn('Что означает сумма?',str(self.parser.await_args.kwargs['history']))

    async def test_one_question_at_a_time_clear_reports_continue(self):
        self.parser.side_effect=[dict(SYMBAT,questions=['Первый вопрос?']),dict(SYMBAT,questions=['Второй вопрос?']),dict(SYMBAT)]
        keys=[self.add(str(i),f'Отчёт {i}') for i in range(3)]
        for _ in keys:
            await self.engine.tick()
        self.assertEqual([self.engine.queue.case(k)['state'] for k in keys],['waiting','needs_answer','done'])
        self.execute.assert_awaited_once()

    async def test_uncertain_write_is_never_retried_after_restart_or_new_tick(self):
        async def uncertain(plan,alt,store,**kwargs):
            store.begin_execution(FIRST,plan.appointment_id)
            raise TimeoutError
        self.execute.side_effect=uncertain
        key=self.add()
        await self.engine.tick()
        self.engine=self.make_engine()
        await self.engine.tick()
        self.assertEqual(self.engine.queue.case(key)['state'],'blocked')
        self.execute.assert_awaited_once()

    async def test_interrupted_executing_reconciles_done_without_financial_retry(self):
        key=self.add()
        self.engine.queue.update(key,state='executing',appointment=self.appt.id)
        self.store.begin_execution(FIRST,self.appt.id)
        self.store.finish(FIRST,self.appt.id,'done')
        await self.engine.tick()
        self.assertEqual(self.engine.queue.case(key)['state'],'done')
        self.execute.assert_not_awaited()
        self.parser.assert_not_awaited()

    async def test_pause_during_preflight_prevents_execution(self):
        async def pause(*args):
            self.engine.queue.enable(OWNER,False)
        self.prepare.side_effect=pause
        key=self.add()
        await self.engine.tick()
        self.execute.assert_not_awaited()
        self.assertEqual(self.engine.queue.case(key)['state'],'queued')

    async def test_equal_price_zone_description_requires_clarification(self):
        self.appt=replace(self.appt,services=[{'name':'Комплекс 2','price':702000,'id':40}])
        self.alt.list_confirmed_appointments.return_value=[self.appt]
        self.parser.return_value=dict(SYMBAT,membership_visit=False,total=702000,
                                      main_services=[{'name':'Ноги и руки полностью','price':702000}],
                                      payments=[{'method':'cash','amount':702000}])
        key=self.add()
        await self.engine.tick()
        self.execute.assert_not_awaited()
        self.assertEqual(self.engine.queue.case(key)['state'],'waiting')

    async def test_other_owner_cannot_answer_and_new_report_does_not_overwrite_question(self):
        self.parser.return_value=dict(SYMBAT,questions=['Что означает сумма?'])
        key=self.add()
        await self.engine.tick()
        m=message()
        outsider=m.model_copy(update={'from_user':m.from_user.model_copy(update={'id':OWNER+1})})
        self.assertFalse(await self.engine.route(outsider))
        self.engine.queue.expect_new(OWNER)
        with patch.object(Message,'answer',new=AsyncMock()):
            await self.engine.route(m.model_copy(update={'message_id':2,'text':'Другой клиент'}))
        self.assertEqual(self.engine.queue.case(key)['state'],'waiting')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM auto_cases').fetchone()[0],2)

    async def test_daily_requires_all_reports_and_fresh_closed_schedule_once(self):
        key=self.add()
        self.engine.queue.update(key,state='waiting')
        await self.engine.daily()
        self.bot.send_message.assert_not_awaited()
        self.engine.queue.update(key,state='done')
        self.alt.list_appointments.return_value=[self.appt]
        await self.engine.daily()
        self.bot.send_message.assert_not_awaited()
        self.alt.list_appointments.return_value=[replace(self.appt,attendance=1)]
        await self.engine.daily()
        await self.engine.daily()
        self.bot.send_message.assert_awaited_once()
        self.assertIn('Можно проверить',self.bot.send_message.await_args.args[1])

    async def test_daily_needs_caught_up_group_and_cannot_close_working_day_early(self):
        key=self.add()
        self.engine.queue.update(key,state='done')
        from report_watch import ReportInbox
        inbox=ReportInbox(self.store.db)
        inbox.bind(OWNER,-10,'Группа',FIRST)
        inbox.enable(OWNER,True)
        await self.engine.daily()
        self.bot.send_message.assert_not_awaited()
        with self.store.db:
            self.store.db.execute('INSERT INTO watch_scans VALUES (?,?,1)',(-10,time.time()))
        await self.engine.daily()
        self.bot.send_message.assert_awaited_once()
        self.bot.send_message.reset_mock()
        self.engine.queue.update(key,day='2026-11-03')
        self.alt._request=AsyncMock(return_value={'data':[{'date':'2026-11-03','staff_id':self.appt.team_member_id,'slots':[{'from':'09:00','to':'23:00'}]}]})
        await self.engine.daily()
        self.bot.send_message.assert_not_awaited()

    async def test_cache_saves_ai_calls_but_is_private_and_does_not_cache_failures(self):
        cache=CachedParser(self.store.db,self.parser)
        first=await cache('report',owner=OWNER,location=FIRST)
        self.assertEqual(await cache('report',owner=OWNER,location=FIRST),first)
        self.parser.assert_awaited_once()
        await cache('report',owner=OWNER+1,location=FIRST)
        self.assertEqual(self.parser.await_count,2)
        self.parser.side_effect=TimeoutError
        for _ in range(2):
            with self.assertRaises(TimeoutError):
                await cache('different',owner=OWNER,location=FIRST)
        self.assertEqual(self.parser.await_count,4)

    async def test_identical_copy_of_done_report_needs_no_ai_and_no_repeat_payment(self):
        key=self.add()
        await self.engine.tick()
        copy=self.add('copy')
        await self.engine.tick()
        self.parser.assert_awaited_once()
        self.execute.assert_awaited_once()
        self.assertEqual(self.engine.queue.case(copy)['state'],'done')

    async def test_source_visit_date_is_kept_even_before_first_parse(self):
        key=self.engine.queue.add('dated',OWNER,OWNER,FIRST,'Имя\nДата 21.10',datetime(2026,11,3).date())
        self.assertEqual(self.engine.queue.case(key)['day'],'2026-10-21')

    async def test_session_number_follows_altegio(self):
        # Owner rule 2026-12-09: a miscounted session number in the report does not stop the visit.
        self.parser.return_value=dict(SYMBAT,membership_session=4)
        async def prepare(plan,alt):
            plan.execution_quote={'payments':[{'kind':'pay_membership','total':5,'before':3,'type_title':'Комплекс 1 х5'}]}
        self.prepare.side_effect=prepare
        self.add('session','session')
        await self.engine.tick()
        self.execute.assert_awaited_once()

    async def test_membership_type_and_total_conflicts_stop_before_any_write(self):
        for changes in ({'membership_type_name':'Комплекс 2'},
                        {'membership_total_visits':7}):
            with self.subTest(changes=changes):
                self.parser.return_value=dict(SYMBAT,**changes)
                async def prepare(plan,alt):
                    plan.execution_quote={'payments':[{'kind':'pay_membership','total':5,'before':3,'type_title':'Комплекс 1 х5'}]}
                self.prepare.side_effect=prepare
                key=self.add(str(changes),str(changes))
                await self.engine.tick()
                self.assertIn(self.engine.queue.case(key)['state'],('waiting','needs_answer'))
        self.execute.assert_not_awaited()

    async def test_complete_template_avoids_ai_entirely(self):
        text='Сымбат 09:00\nПо абонементу\nСлед сеанс 31.01\nДата 2.11.2026'
        self.add(text=text)
        await self.engine.tick()
        self.parser.assert_not_awaited()
        self.execute.assert_awaited_once()


if __name__=='__main__':
    unittest.main()
