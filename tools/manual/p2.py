def sub(p,old,new):
    s=open(p,encoding='utf-8').read();assert s.count(old)==1,(p,old);open(p,'w',encoding='utf-8').write(s.replace(old,new))
P='test_processing_days.py'
sub(P,"""        old=self.f.add();later=self.add_later();self.q.update(old,state='done')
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
        self.assertFalse(self.q.days.allowed(self.q.case(later)))""",
"""        old=self.f.add();later=self.add_later();self.q.update(old,state='done')
        self.assertTrue(self.q.days.allowed(self.q.case(later)))  # Later days no longer wait (owner rule 11.12).
        self.f.alt.list_appointments.return_value=[self.f.appt]  # Unreported confirmed client remains.
        await self.engine.verify_processing_day(OWNER)
        self.assertFalse(self.q.days.finished(OWNER,TODAY.isoformat()))
        self.f.alt.list_appointments.return_value=[]
        await self.engine.verify_processing_day(OWNER)
        self.assertTrue(self.q.days.finished(OWNER,TODAY.isoformat()))
        self.assertTrue(AutoQueue(self.f.store.db).days.allowed(self.q.case(later)))
        # A late report reopens its old day without holding back the newer one.
        self.f.add(key='late-old-report')
        self.assertFalse(self.q.days.finished(OWNER,TODAY.isoformat()))
        self.assertTrue(self.q.days.allowed(self.q.case(later)))""")
sub(P,"""    async def test_old_report_arriving_during_preflight_blocks_all_writes(self):""","""    async def test_old_report_arriving_during_preflight_does_not_stop_later_day(self):""")
sub(P,"""        await self.engine.process(self.q.case(later))
        self.f.parser.assert_awaited_once()
        self.f.execute.assert_not_awaited()
        self.assertEqual(self.q.case(later)['state'],'queued')
        self.assertIsNone(self.q.journal(FIRST,self.f.appt.id))""","""        await self.engine.process(self.q.case(later))
        self.f.parser.assert_awaited_once()
        self.f.execute.assert_awaited_once()""")
sub(P,"""    async def test_future_questions_are_saved_without_asking_them_yet(self):
        old=self.f.add();later=self.add_later()
        self.q.update(old,state='queued',retry_after=time.time()+3600)
        self.q.update(later,state='needs_answer',question='Как оплатили?')
        await self.engine.notify()
        self.f.bot.send_message.assert_not_awaited()""","""    async def test_later_day_questions_are_asked_while_earlier_day_is_open(self):
        old=self.f.add();later=self.add_later()
        self.q.update(old,state='queued',retry_after=time.time()+3600)
        self.q.update(later,state='needs_answer',question='Как оплатили?')
        await self.engine.notify()
        self.f.bot.send_message.assert_awaited()""")
sub(P,"""    async def test_unimported_report_in_another_paused_branch_still_blocks_next_day(self):""","""    async def test_unimported_report_in_another_paused_branch_does_not_block_next_day(self):""")
sub(P,"""            self.q.db.execute('UPDATE watch_groups SET enabled=0 WHERE group_id=-10')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))
        await self.engine.process(self.q.case(later))
        self.f.parser.assert_not_awaited()
        self.f.execute.assert_not_awaited()""","""            self.q.db.execute('UPDATE watch_groups SET enabled=0 WHERE group_id=-10')
        self.assertTrue(self.q.days.allowed(self.q.case(later)))""")
sub(P,"""        self.assertEqual(self.q.case(old)['state'],'archived')
        self.assertFalse(self.q.days.allowed(self.q.case(later)))""","""        self.assertEqual(self.q.case(old)['state'],'archived')
        self.assertFalse(self.q.days.finished(OWNER,TODAY.isoformat()))""")
sub(P,"""            self.q.db.execute('INSERT INTO auto_progress VALUES(?,?,?,?)',(OWNER,FIRST,TODAY.isoformat(),'x'))
        self.assertFalse(self.q.days.allowed(self.q.case(later)))""","""            self.q.db.execute('INSERT INTO auto_progress VALUES(?,?,?,?)',(OWNER,FIRST,TODAY.isoformat(),'x'))
        self.assertTrue(self.q.days.allowed(self.q.case(later)))""")
