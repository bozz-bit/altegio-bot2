"""Reviewed extraction is scoped data; live financial validation is still required."""
import sqlite3
import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from parser_cache import CachedParser
from schemas import Report
from report_templates import SUPPORTED_MEMORIES


class ParserReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.result=Report(client='Клиент',time='10:00',report_date={'day':3,'month':12,'year':2026},
                           main_services=[],promo=False,deposit_used=0,payments=[],membership_visit=True,
                           pledge=0,next_service=None,next_visit={'day':4,'month':1,'time':None},
                           total=None,questions=[]).model_dump()
        self.parser=AsyncMock(return_value=self.result)
        self.cache=CachedParser(self.db,self.parser)

    def tearDown(self):
        self.db.close()

    async def test_exact_review_avoids_ai_and_returns_fresh_validated_data(self):
        self.cache.remember_reviewed('Исходный отчёт',self.result,owner=1,location=2,reviewer='Codex')
        value=await self.cache('Исходный отчёт',owner=1,location=2)
        value['client']='Changed'
        again=await self.cache('Исходный отчёт',owner=1,location=2)
        self.assertEqual(again['client'],'Клиент')
        self.parser.assert_not_awaited()
        self.assertEqual(self.db.execute('SELECT reviewer,hits FROM parser_reviews').fetchone(),('Codex',2))

    async def test_cached_wrong_date_is_fixed_from_next_reception_label_without_an_ai_call(self):
        text='Клиент\nДата 04.12.2026\nСЛЕД ПРИЕМ 09.01.27 в 15:00'
        wrong=dict(self.result,report_date={'day':9,'month':1,'year':2027},next_visit=None)
        self.cache.remember_reviewed(text,wrong,owner=1,location=2,reviewer='Fixture')
        value=await self.cache(text,owner=1,location=2)
        self.assertEqual(value['report_date'],{'day':4,'month':12,'year':2026})
        self.assertEqual(value['next_visit'],{'day':9,'month':1,'year':2027,'time':'15:00'})
        self.assertEqual(value['payments'],wrong['payments'])
        self.parser.assert_not_awaited()

    async def test_owner_branch_history_and_rules_changes_invalidate_review(self):
        for kwargs in ({'owner':3,'location':2},{'owner':1,'location':3},
                       {'owner':1,'location':2,'history':[{'role':'user','content':'Поправка'}]},
                       {'owner':1,'location':2,'memories':['Новое правило']}):
            with self.subTest(kwargs=kwargs):
                self.cache.remember_reviewed('Исходный отчёт',self.result,owner=1,location=2,reviewer='Codex')
                await self.cache('Исходный отчёт',**kwargs)
        self.assertEqual(self.parser.await_count,4)
        self.cache.version='changed'
        await self.cache('Исходный отчёт',owner=1,location=2)
        self.assertEqual(self.parser.await_count,5)

    async def test_invalid_or_expired_reviews_are_not_trusted(self):
        with self.assertRaises(ValidationError):
            self.cache.remember_reviewed('Отчёт',dict(self.result,payments=[{'method':'cash','amount':-1}]),owner=1,location=2,reviewer='Codex')
        with self.assertRaises(ValueError):
            self.cache.remember_reviewed('Отчёт',self.result,owner=1,location=2,reviewer='')
        self.cache.remember_reviewed('Отчёт',self.result,owner=1,location=2,reviewer='Codex')
        self.db.execute('UPDATE parser_reviews SET created=0')
        await self.cache('Отчёт',owner=1,location=2)
        self.parser.assert_awaited_once()

    async def test_builtin_paid_before_memory_uses_template_but_new_rule_does_not(self):
        text='Клиентка 10:30\nПо аб N1 4/5\nПроплата\nСлед сеанс 4.01'
        memory={'trigger':'проплата','rule':SUPPORTED_MEMORIES['проплата'],'kind':'terminology'}
        parsed=await self.cache(text,owner=1,location=2,memories=[memory])
        self.assertEqual(parsed['debt'],0)
        self.parser.assert_not_awaited()
        await self.cache(text,owner=1,location=2,memories=[dict(memory,rule='Другая трактовка пользователя')])
        self.parser.assert_awaited_once()

    async def test_transport_compression_reuses_old_canonical_reviews_with_same_scope_and_expiry(self):
        import json,time
        legacy=self.cache.key('Проверенный отчёт',1,2,version=self.cache.legacy_version)
        created=time.time()-100
        with self.db:self.db.execute('INSERT INTO parser_reviews VALUES(?,?,?,?,0)',(legacy,json.dumps(self.result),'Original reviewer',created))
        result=await self.cache('Проверенный отчёт',owner=1,location=2)
        self.assertEqual(result,self.result)
        self.parser.assert_not_awaited()
        key=self.cache.key('Проверенный отчёт',1,2)
        self.assertEqual(self.db.execute('SELECT reviewer,created FROM parser_reviews WHERE key=?',(key,)).fetchone(),('Original reviewer',created))
        await self.cache('Проверенный отчёт',owner=1,location=3)
        self.parser.assert_awaited_once()
