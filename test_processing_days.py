import json
import time
import unittest
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch

from aiogram.types import Message
import bot
from executor import execute_no_show

from auto_closing import AutoQueue
from report_parser import explicit_report_date
from watch_menu import source_report
from test_locations import OWNER,FIRST,SECOND,message,callback
from test_rules import TODAY,SYMBAT
import test_auto_closing as automatic


class ProcessingDayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f=automatic.AutomaticClosingTests()
        await self.f.asyncSetUp()
        self.engine=self.f.engine
        self.q=self.engine.queue

    async def asyncTearDown(self):await self.f.asyncTearDown()

    def add_later(self):
        return self.q.add('later',OWNER,OWNER,FIRST,'Клиентка\nДата 03.11.2026',TODAY+timedelta(days=1))

    async def test_unresolved_previous_day_blocks_next_day_before_ai_and_execution(self):
        old=self.f.add()
        later=self.add_later()
        for state in ('needs_answer','waiting','blocked','queued','executing'):
            with self.subTest(state=state):
                self.q.update(old,state=state,retry_after=time.time()+3600)
                await self.engine.process(self.q.case(later))
                self.f.parser.assert_not_awaited()
                self.f.execute.assert_not_awaited()
                self.assertEqual(self.q.days.blocking_day(OWNER,self.q.case(later)['day']),TODAY.isoformat())

    async def test_owner_manual_day_handoff_skips_old_day_without_verifying_or_claiming_completion(self):
        old=self.f.add();later=self.add_later()
        self.q.days.hand_over(OWNER,TODAY.isoformat(),time.time())
        self.assertTrue(self.q.days.allowed(self.q.case(later)))
        self.assertFalse(self.q.days.allowed(self.q.case(old)))
        self.assertEqual(self.q.days.current(OWNER),self.q.case(later)['day'])
        await self.engine.process(self.q.case(old))
        await self.engine.daily()
        self.f.parser.assert_not_awaited();self.f.execute.assert_not_awaited()
        self.f.alt.list_appointments.assert_not_awaited()
        self.assertFalse(self.q.db.execute('SELECT 1 FROM auto_day_completion').fetchone())
        late=self.f.add(key='late-human-day')
        self.assertFalse(self.q.days.allowed(self.q.case(late)))
        self.assertTrue(AutoQueue(self.f.store.db).days.allowed(self.q.case(later)))

    async def test_last_report_done_still_requires_live_day_verification(self):
        old=self.f.add();later=self.add_later();self.q.update(old,state='done')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        self.f.alt.list_appointments.return_value=[self.f.appt]  # Unreported confirmed client remains.
        await self.engine.verify_processing_day(OWNER)
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        self.f.alt.list_appointments.return_value=[]
        await self.engine.verify_processing_day(OWNER)
        self.assertTrue(self.q.days.allowed(self.q.case(later)))
        self.assertTrue(AutoQueue(self.f.store.db).days.allowed(self.q.case(later)))
        # A late report reopens its old day and blocks the newer one again.
        self.f.add(key='late-old-report')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))

    async def test_old_report_arriving_during_preflight_blocks_all_writes(self):
        later=self.add_later()
        day=TODAY+timedelta(days=1)
        self.f.appt=replace(self.f.appt,starts_at=f'{day}T09:00:00')
        self.f.alt.list_confirmed_appointments.return_value=[self.f.appt]
        self.f.parser.return_value=dict(SYMBAT,report_date={'day':day.day,'month':day.month,'year':day.year})
        async def prepare(*args,**kwargs):self.f.add(key='arrived-during-read')
        self.f.prepare.side_effect=prepare
        await self.engine.process(self.q.case(later))
        self.f.parser.assert_awaited_once()
        self.f.execute.assert_not_awaited()
        self.assertEqual(self.q.case(later)['state'],'queued')
        self.assertIsNone(self.q.journal(FIRST,self.f.appt.id))

    async def test_date_correction_can_move_a_saved_report_back_to_the_open_day(self):
        self.f.add();later=self.add_later()
        history=[{'role':'user','content':'Клиентка\nДата 03.11.2026'},{'role':'assistant','content':'Уточните данные.'}]
        self.q.update(later,history=json.dumps(history),next_text='За 02.11.2026')
        self.f.parser.side_effect=RuntimeError('Stop after date scheduling for this test')
        await self.engine.process(self.q.case(later))
        self.assertEqual(self.q.case(later)['day'],TODAY.isoformat())
        self.f.parser.assert_awaited_once()

    async def test_future_questions_are_saved_without_asking_them_yet(self):
        old=self.f.add();later=self.add_later()
        self.q.update(old,state='queued',retry_after=time.time()+3600)
        self.q.update(later,state='needs_answer',question='Как оплатили?')
        await self.engine.notify()
        self.f.bot.send_message.assert_not_awaited()

    async def test_unimported_report_in_another_paused_branch_still_blocks_next_day(self):
        later=self.add_later();inbox=self.q.inbox
        inbox.bind(OWNER,-10,'Старый день',SECOND)
        inbox.enable(OWNER,True)
        inbox.lock_scope(OWNER,{-10:SECOND})
        with self.q.db:
            self.q.db.execute('INSERT INTO watch_reports(group_id,message_id,owner,location,body,source_date) VALUES(?,?,?,?,?,?)',
                              (-10,1,OWNER,SECOND,'Сымбат\nПо абонементу\nПолностью оплачен\nДата 02.11.2026','2026-11-03T05:00:00+00:00'))
            self.q.db.execute('UPDATE watch_groups SET enabled=0 WHERE group_id=-10')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        await self.engine.process(self.q.case(later))
        self.f.parser.assert_not_awaited()
        self.f.execute.assert_not_awaited()

    async def test_clearing_inbox_is_reversible_and_does_not_finish_the_old_day(self):
        old=self.f.add();later=self.add_later()
        self.q.update(old,state='needs_answer',question='Как оплатили?')
        self.assertEqual(self.q.archive_inbox(OWNER)[0],2)
        self.assertEqual(self.q.case(old)['state'],'archived')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        from clarification_menu import pending_page
        self.assertIn('Ожидают уточнения: 0',pending_page(self.q,OWNER)[0])
        self.q.restore_inbox(OWNER)
        self.assertEqual(self.q.case(old)['state'],'needs_answer')
        self.assertEqual(self.q.case(old)['question'],'Как оплатили?')

    async def test_delete_day_removes_reports_for_good_and_unblocks_next_day(self):
        old=self.f.add();later=self.add_later()
        self.q.update(old,state='needs_answer',question='Как оплатили?',question_message=77)
        with self.q.db:
            self.q.db.execute('INSERT INTO auto_reply_selection VALUES(?,?,?)',(OWNER,OWNER,old))
            self.q.db.execute('INSERT INTO auto_question_messages VALUES(?,?,?,?,?)',(OWNER,OWNER,77,old,'r'))
            self.q.db.execute('INSERT INTO auto_daily VALUES(?,?,?,?)',(OWNER,FIRST,TODAY.isoformat(),1))
            self.q.db.execute('INSERT INTO auto_progress VALUES(?,?,?,?)',(OWNER,FIRST,TODAY.isoformat(),'x'))
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        self.assertEqual(self.q.day_summary(OWNER,[TODAY.isoformat()])[0],1)
        self.assertEqual(self.q.delete_days(OWNER,[TODAY.isoformat()])[0],1)
        self.assertIsNone(self.q.case(old))
        for table in ('auto_reply_selection','auto_question_messages','auto_daily','auto_progress'):
            self.assertFalse(self.q.db.execute(f'SELECT 1 FROM {table}').fetchone(),table)
        self.assertTrue(self.q.days.allowed(self.q.case(later)))
        self.assertEqual(self.q.days.current(OWNER),self.q.case(later)['day'])
        # Это не архив: восстановить нельзя.
        self.assertFalse(self.q.db.execute('SELECT 1 FROM inbox_archive').fetchone())
        self.assertEqual(self.q.restore_inbox(OWNER),0)
        self.assertIsNone(self.q.case(old))

    async def test_delete_day_clears_group_messages_text_and_keeps_other_days_and_journal(self):
        old=self.f.add();later=self.add_later();self.q.update(old,state='done')
        before=self.q.db.execute('SELECT COUNT(*) FROM plans').fetchone()[0]
        with self.q.db:
            self.q.db.execute("INSERT INTO watch_reports(group_id,message_id,owner,location,body,source_date) VALUES(?,?,?,?,?,?)",
                              (-10,5,OWNER,FIRST,'Сымбат\nПо абонементу\nДата визита: %s'%TODAY.strftime('%d.%m.%Y'),'%sT05:00:00+00:00'%TODAY.isoformat()))
        self.q.delete_days(OWNER,[TODAY.isoformat()])
        row=self.q.db.execute("SELECT state,body FROM watch_reports WHERE message_id=5").fetchone()
        self.assertEqual(row,('dismissed',''))
        self.assertIsNotNone(self.q.case(later))
        self.assertEqual(self.q.db.execute('SELECT COUNT(*) FROM plans').fetchone()[0],before)
        self.assertEqual(self.q.delete_days(OWNER,[TODAY.isoformat()]),(0,0))

    async def test_delete_day_refuses_active_processing(self):
        old=self.f.add()
        for state in ('reading','executing'):
            with self.subTest(state=state):
                self.q.update(old,state=state)
                with self.assertRaisesRegex(ValueError,'обрабатывается'):
                    self.q.delete_days(OWNER,[TODAY.isoformat()])
                self.assertIsNotNone(self.q.case(old))

    async def test_days_before_lists_only_older_days_and_delete_past_clears_them(self):
        old=self.f.add();later=self.add_later()
        self.assertEqual(self.q.days_before(OWNER,TODAY+timedelta(days=1)),[TODAY.isoformat()])
        self.assertEqual(self.q.days_before(OWNER,TODAY),[])
        self.q.delete_days(OWNER,self.q.days_before(OWNER,TODAY+timedelta(days=1)))
        self.assertIsNone(self.q.case(old));self.assertIsNotNone(self.q.case(later))

    async def test_completion_checks_bound_branch_even_without_its_report(self):
        old=self.f.add();self.q.update(old,state='done')
        for group,location in ((-10,FIRST),(-20,SECOND)):
            self.q.inbox.bind(OWNER,group,'Филиал',location)
            with self.q.db:self.q.db.execute('INSERT INTO watch_scans VALUES(?,?,1)',(group,time.time()))
        self.q.inbox.lock_scope(OWNER,{-10:FIRST,-20:SECOND});self.q.inbox.enable(OWNER,True)
        other=SimpleNamespace(location_id=SECOND,working_masters=AsyncMock(return_value={}),
                              list_appointments=AsyncMock(return_value=[replace(self.f.appt,location_id=SECOND)]))
        self.engine.alt_factory=lambda **kw:self.f.alt if kw['location_id']==FIRST else other
        await self.engine.verify_processing_day(OWNER)
        self.assertFalse(self.q.days.finished(OWNER,TODAY.isoformat()))
        other.list_appointments.return_value=[]
        await self.engine.verify_processing_day(OWNER)
        self.assertTrue(self.q.days.finished(OWNER,TODAY.isoformat()))
        self.assertEqual(other.list_appointments.await_count,2)

    async def test_manual_mode_cannot_parse_or_confirm_next_day(self):
        self.f.add();self.q.enable(OWNER,False)
        from rules import build_plan
        later=TODAY+timedelta(days=1)
        plan=build_plan(dict(SYMBAT,report_date={'day':later.day,'month':later.month,'year':later.year}),later,FIRST)
        key=self.f.store.put(OWNER,OWNER,'Отчёт',plan,later)
        with patch.object(bot,'store',self.f.store),patch.object(bot,'auto_closer',self.engine), \
             patch.object(bot,'ALLOWED',{OWNER}),patch.object(bot,'local_day',return_value=later), \
             patch.object(bot,'parse_report',new=AsyncMock()) as parse, \
             patch.object(bot,'execute',new=AsyncMock()) as write,patch.object(Message,'answer',new=AsyncMock()):
            await bot.handle_report(message().model_copy(update={'text':'Клиентка\nДата 03.11.2026'}))
            await bot.on_button(callback(f'ok:{key}'))
            parse.assert_not_awaited();write.assert_not_awaited()
            self.assertTrue(self.f.store.get_draft(OWNER,OWNER,FIRST,later))

    async def test_no_show_rechecks_day_after_network_read_before_journal(self):
        later=self.add_later();self.q.update(later,state='done')
        current=replace(self.f.appt,starts_at=f'{TODAY+timedelta(days=1)}T09:00:00')
        async def read(expected):
            self.f.add(key='late')
            return current
        alt=SimpleNamespace(location_id=FIRST,prepare_no_show=AsyncMock(side_effect=read),mark_no_show=AsyncMock())
        result=await execute_no_show(current,alt,self.f.store,
                                     before_write=lambda:self.q.days.blocking_day(OWNER,current.dt.date().isoformat()) is None)
        self.assertIn('Статус не изменён',result)
        alt.mark_no_show.assert_not_awaited()
        self.assertIsNone(self.q.journal(FIRST,current.id))

    def test_dated_report_header_does_not_become_the_message_send_day(self):
        text='03.12.26\nКлиентка\nПо абонементу'
        result=source_report(text,'2026-12-04T05:00:00+00:00',automatic.TZ)
        self.assertEqual(result,text)
        self.assertEqual(explicit_report_date([{'role':'user','content':result}]),{'day':3,'month':12,'year':2026})
