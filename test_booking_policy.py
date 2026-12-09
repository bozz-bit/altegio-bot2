import copy
import unittest
from unittest.mock import AsyncMock,patch

from booking_policy import NO_NEXT_LOCATIONS
from rules import build_plan
from schemas import Report
from executor import prepare_plan,execute
from test_rules import SYMBAT,TODAY
from test_altegio import LOCATION
import test_closing as closing
import test_visit_checkout as checkout


class BookingPolicyTests(unittest.TestCase):
    def test_exact_debt_policy_drops_only_debt_questions_not_unknown_money(self):
        from booking_policy import debt_only_question
        self.assertTrue(debt_only_question('Укажите долг после сегодняшней оплаты или «полностью оплачен».'))
        self.assertFalse(debt_only_question('Уточните долг и оплату следующего визита.'))
        self.assertFalse(debt_only_question('Укажите долг и способ оплаты: наличные или перевод?'))

    def test_three_locations_never_require_or_plan_a_next_visit(self):
        self.assertEqual(NO_NEXT_LOCATIONS,{759379,960963,931882})
        for location in NO_NEXT_LOCATIONS:
            for next_visit in (None,{'day':27,'month':12,'time':'12:00'}):
                with self.subTest(location=location,next=next_visit):
                    p=build_plan(dict(SYMBAT,next_visit=next_visit),TODAY,location)
                    self.assertFalse(p.questions,p.questions)
                    self.assertEqual(p.skip_next_reason,'location_policy')
                    self.assertEqual([s.kind for s in p.steps],['pay_membership','mark_attended'])
        plan=build_plan(dict(SYMBAT,next_visit=None),TODAY,1309808)
        self.assertFalse(plan.questions)
        self.assertEqual(plan.skip_next_reason,'no_next_date')

    def test_booking_questions_are_irrelevant_but_financial_questions_remain(self):
        p=build_plan(dict(SYMBAT,next_visit=None,questions=['Укажите дату следующей записи.']),TODAY,931882)
        self.assertFalse(p.questions,p.questions)
        p=build_plan(dict(SYMBAT,next_visit=None,questions=['Уточните долг и оплату следующего визита.']),TODAY,931882)
        self.assertTrue(p.questions)
        self.assertFalse(p.steps)

    def test_new_purchase_and_old_topup_keep_financial_steps_without_next(self):
        for flag in ('membership_purchase','membership_topup'):
            report=dict(SYMBAT,next_visit=None,payments=[{'method':'cash','amount':100000}],
                        membership_session=1,membership_total_visits=5,**{flag:True})
            p=build_plan(report,TODAY,960963)
            self.assertFalse(p.questions,p.questions)
            self.assertEqual(p.skip_next_reason,'location_policy')
            self.assertEqual(p.steps[-1].kind,'mark_attended')
            self.assertEqual(sum(s.kind=='redeem_visit_membership' for s in p.steps),1)
            self.assertNotIn('create_next',[s.kind for s in p.steps])


class NoNextExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_date_closes_ordinary_branch_without_any_future_calendar(self):
        f=closing.ClosingTests();f.setUp()
        try:
            with patch.object(f.alt,'_booking_services',new=AsyncMock(side_effect=AssertionError('No future service reads'))) as future:
                report=dict(SYMBAT,client=f.raw['client']['name'],report_date={'day':2,'month':1,'year':2020},next_visit=None)
                p=build_plan(report,TODAY,LOCATION)
                p.appointment_id,p.client_id=10,20
                self.assertEqual(p.skip_next_reason,'no_next_date')
                await prepare_plan(p,f.alt)
                result=await execute(p,f.alt,f.store)
                self.assertNotIn('❌',result,result)
                self.assertEqual(f.raw['attendance'],1)
                self.assertIsNone(f.created)
                future.assert_not_awaited()
        finally:f.tearDown()
    async def test_ordinary_redemption_checks_money_without_loading_any_future_calendar(self):
        f=closing.ClosingTests();f.setUp()
        try:
            with patch('booking_policy.NO_NEXT_LOCATIONS',frozenset({LOCATION})),patch.object(f.alt,'_booking_services',new=AsyncMock(side_effect=AssertionError('No future service reads'))) as future:
                report=dict(SYMBAT,client=f.raw['client']['name'],report_date={'day':2,'month':1,'year':2020},next_visit=None)
                p=build_plan(report,TODAY,LOCATION)
                p.appointment_id,p.client_id=10,20
                await prepare_plan(p,f.alt)
                self.assertIsNone(p.execution_quote['next'])
                result=await execute(p,f.alt,f.store)
                self.assertNotIn('❌',result,result)
                self.assertEqual(f.raw['attendance'],1)
                self.assertIsNone(f.created)
                future.assert_not_awaited()
        finally:f.tearDown()

    async def test_new_purchase_and_existing_topup_finish_in_the_visit_without_booking(self):
        for topup in (False,True):
            f=checkout.VisitCheckoutTests();f.setUp()
            try:
                with self.subTest(topup=topup),patch('booking_policy.NO_NEXT_LOCATIONS',frozenset({LOCATION})),patch.object(f.alt,'_booking_services',new=AsyncMock(side_effect=AssertionError('No next service reads'))) as future:
                    plan=await f.prepared(topup=topup)
                    self.assertEqual(plan.skip_next_reason,'location_policy')
                    result=await execute(plan,f.alt,f.store)
                    self.assertNotIn('❌',result,result)
                    self.assertEqual(f.current.raw['attendance'],1)
                    self.assertIsNone(f.current.created)
                    self.assertNotIn('create_next',[s.kind for s in plan.steps])
                    future.assert_not_awaited()
            finally:f.tearDown()


class NextServiceTitleTests(unittest.IsolatedAsyncioTestCase):
    async def test_le_prefix_is_ignored_only_without_exact_title(self):
        from altegio import Altegio
        for catalog, expected in (([('5', 'Комплекс 2')], 5), ([('5', 'Комплекс 2'), ('6', 'ЛЭ Комплекс 2')], 6)):
            with self.subTest(catalog=catalog):
                alt = Altegio(location_id=1323705)
                async def request(method, path, **kw):
                    if path.endswith('/services'):
                        return {'data': [{'id': i, 'attributes': {'title': t}} for i, t in catalog]}
                    if path.startswith('/locations/'):
                        return {'data': {'relationships': {'resources': {'data': []}}, 'attributes': {'title': 'Комплекс 2'}}, 'included': []}
                    return {'data': {'id': expected, 'title': 'Комплекс 2', 'active': 1, 'is_multi': False,
                                     'price_min': 500000, 'price_max': 500000, 'staff': [{'id': 30, 'seance_length': 3600}]}}
                with patch.object(alt, '_request', new=AsyncMock(side_effect=request)):
                    result = await alt._booking_services([1], 'ЛЭ Комплекс 2')
                self.assertEqual([s['id'] for s in result], [expected])
