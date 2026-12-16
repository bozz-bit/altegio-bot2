def sub(p,old,new):
    s=open(p,encoding='utf-8').read();assert s.count(old)==1,(p,old);open(p,'w',encoding='utf-8').write(s.replace(old,new))
sub('processing_days.py',"""    def allowed(self,case):
        return self.in_scope(case) and not self.is_manual(case['owner'],case['day']) and self.blocking_day(case['owner'],case['day']) is None""",
"""    def allowed(self,case):
        # Owner rule 11.12: reports close automatically as they arrive; an unresolved earlier day
        # (questions to admins) no longer holds back later days. Handed-over days stay skipped.
        return self.in_scope(case) and not self.is_manual(case['owner'],case['day'])""")
sub('test_processing_days.py',"""    async def test_unresolved_previous_day_blocks_next_day_before_ai_and_execution(self):
        old=self.f.add()
        later=self.add_later()
        for state in ('needs_answer','waiting','blocked','queued','executing'):
            with self.subTest(state=state):
                self.q.update(old,state=state,retry_after=time.time()+3600)
                await self.engine.process(self.q.case(later))
                self.f.parser.assert_not_awaited()
                self.f.execute.assert_not_awaited()
                self.assertEqual(self.q.days.blocking_day(OWNER,self.q.case(later)['day']),TODAY.isoformat())""",
"""    async def test_unresolved_previous_day_does_not_hold_back_next_day(self):
        old=self.f.add()
        later=self.add_later()
        for state in ('needs_answer','waiting','blocked','queued','executing'):
            with self.subTest(state=state):
                self.q.update(old,state=state,retry_after=time.time()+3600)
                self.assertTrue(self.q.days.allowed(self.q.case(later)))
                # The unfinished day is still reported (no «всё закрыто» summary for later days).
                self.assertEqual(self.q.days.blocking_day(OWNER,self.q.case(later)['day']),TODAY.isoformat())""")
