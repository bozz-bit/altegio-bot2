import unittest
from datetime import date
from dataclasses import replace
from unittest.mock import AsyncMock,patch

from booking_policy import client_books_self
from rules import build_plan,next_datetime
from executor import prepare_plan,execute
from altegio import Altegio,AltegioError
from visit_flow import match_report,bind_report
from test_rules import SYMBAT,TODAY
from test_altegio import LOCATION,appointment
import test_closing as closing


class ReportDefaultsTests(unittest.IsolatedAsyncioTestCase):
    def test_cyrillic_zone_alias_needs_same_zone_and_exact_price(self):
        a=replace(appointment(),services=[{'id':1,'name':'Зона ХL','price':411000}])
        p=dict(SYMBAT,client=a.client_name,time=a.dt.strftime('%H:%M'),membership_visit=False,main_services=[{'name':'Зона XL','price':411000}])
        self.assertEqual(bind_report(p,a)['main_services'],[{'name':'Зона ХL','price':411000}])
        for changes in ({'name':'Зона L','price':411000},{'name':'Зона XL','price':410000}):
            self.assertEqual(bind_report(dict(p,main_services=[changes]),a)['main_services'],[changes])

    def test_year_boundary_rolls_only_current_year_winter_dates(self):
        now=date(2026,12,4)
        self.assertEqual(next_datetime({'day':6,'month':1,'year':2026,'time':'11:00'},now).isoformat(),'2027-01-06T11:00:00')
        for value in ({'day':6,'month':1,'year':2025},{'day':20,'month':11,'year':2026}):
            with self.assertRaises(ValueError):next_datetime(value,now)
        with self.assertRaises(ValueError):next_datetime({'day':6,'month':1,'year':2026},date(2026,5,4))

    def test_self_booking_requires_explicit_intent_without_a_fixed_next_date(self):
        def check(text):return client_books_self([{'role':'user','content':text}])
        self.assertTrue(check('В феврале или марте сама напишет.'))
        self.assertTrue(check('Закрыть без следующей записи.'))
        self.assertFalse(check('Даты пока нет.'))
        self.assertFalse(check('Она не сама запишется.'))
        self.assertFalse(check('Сама запишется.\nСлед сеанс 15.01 11:00'))
        self.assertFalse(build_plan(dict(SYMBAT,next_visit=None),TODAY,LOCATION,self_booking=True).questions)
        p=build_plan(dict(SYMBAT,next_visit=None,questions=['Уточните сумму оплаты.']),TODAY,LOCATION,self_booking=True)
        self.assertTrue(p.questions);self.assertFalse(p.steps)

    async def test_self_booking_finishes_redemption_without_a_future_calendar(self):
        f=closing.ClosingTests();f.setUp()
        try:
            with patch.object(f.alt,'_booking_services',new=AsyncMock(side_effect=AssertionError('Unexpected next booking'))):
                p=build_plan(dict(SYMBAT,client=f.raw['client']['name'],report_date={'day':2,'month':1,'year':2020},next_visit=None),TODAY,LOCATION,self_booking=True)
                p.appointment_id,p.client_id=10,20
                await prepare_plan(p,f.alt)
                self.assertEqual(p.execution_quote['skip_next_reason'],'client_self_booking')
                result=await execute(p,f.alt,f.store)
                self.assertNotIn('❌',result,result);self.assertEqual(f.raw['attendance'],1);self.assertIsNone(f.created)
        finally:f.tearDown()

    async def test_small_time_difference_needs_one_exact_name_and_matching_service(self):
        a=replace(appointment(),client_name='Клиентка',starts_at=f'{TODAY}T11:20:00')
        report=dict(SYMBAT,client='Клиентка',time='11:30',main_services=[{'name':a.services[0]['name'],'price':a.services[0]['price']}])
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[a])):
            found=await match_report(report,Altegio(LOCATION),TODAY)
            bound=bind_report(report,found)
            self.assertEqual(bound['time'],'11:20');self.assertFalse(bound['questions'])
            # The only record with this exact name that day is found whatever the reported time.
            for changes in ({'time':'11:36'},{'time':'14:00'},{'main_services':[]}):
                with self.subTest(changes=changes):
                    found=await match_report(dict(report,**changes),Altegio(LOCATION),TODAY)
                    self.assertEqual(bind_report(dict(report,**changes),found)['time'],'11:20')
            for changes in ({'client':'Клиенткка'},):
                with self.subTest(changes=changes),self.assertRaises(AltegioError):
                    await match_report(dict(report,**changes),Altegio(LOCATION),TODAY)
        other=replace(a,id=a.id+1,starts_at=f'{TODAY}T11:25:00')
        with patch.object(Altegio,'list_confirmed_appointments',new=AsyncMock(return_value=[a,other])):
            with self.assertRaises(AltegioError):await match_report(report,Altegio(LOCATION),TODAY)
