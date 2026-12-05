import unittest
from datetime import date
from unittest.mock import patch

import test_visit_checkout as fixtures
import test_membership_purchase as purchase
from executor import execute,prepare_plan
from rules import build_plan
from report_parser import apply_report_dates
from altegio import AltegioError


class PurchaseBonusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=fixtures.VisitCheckoutTests();self.f.setUp()
        self.bonus_calls=[];self.timeout=False
        original=self.f.request
        async def request(method,path,**kw):
            if method=='POST' and path.endswith('/memberships/80/set_balance'):
                self.bonus_calls.append(kw['json'])
                self.f.current.member['united_balance']=kw['json']['united_balance_services_count']
                if self.timeout:raise TimeoutError()
                return {'data':{}}
            return await original(method,path,**kw)
        self.patch=patch.object(self.f.alt,'_request',new=request);self.patch.start()

    def tearDown(self):
        self.patch.stop();self.f.tearDown()

    def plan(self,*,override=True):
        r=purchase.report(membership_price=710000 if override else 700000,
                          membership_bonus_visits=1,debt=0,certificate_used=0,
                          payments=[{'method':'transfer','amount':710000 if override else 700000}],
                          total=710000 if override else 700000)
        p=build_plan(r,date(2026,12,4),self.f.alt.location_id)
        self.assertFalse(p.questions,p.questions)
        p.appointment_id,p.client_id=10,20
        if override:p.membership_purchase['price_override']={'type':900,'expected_price':700000,'price':710000}
        return p

    async def test_bonus_and_owner_price_only_affect_current_purchase(self):
        p=self.plan();await prepare_plan(p,self.f.alt)
        self.assertFalse(self.bonus_calls);self.assertFalse(self.f.current.posts)
        self.assertEqual(p.execution_quote['purchase']['total'],10)
        result=await execute(p,self.f.alt,self.f.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.bonus_calls,[{'united_balance_services_count':10}])
        self.assertEqual(self.f.current.member['united_balance'],9)
        self.assertEqual(self.f.current.created['comment'],'ост 9/10')
        self.assertEqual(sum(x['amount'] for x in self.f.current.sale['state']['payment_transactions']),710000)
        self.assertEqual(self.f.f.kind['cost'],700000)
        self.assertEqual(self.f.f.cards[0]['balance'],100000)
        await execute(p,self.f.alt,self.f.store)
        self.assertEqual(len(self.bonus_calls),1)

    async def test_changed_catalog_price_blocks_sale_before_writes(self):
        p=self.plan();p.membership_purchase['price_override']['expected_price']=699999
        with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
        self.assertFalse(self.bonus_calls);self.assertFalse(self.f.current.posts)

    async def test_uncertain_bonus_does_not_repeat_or_accept_money(self):
        p=self.plan(override=False);await prepare_plan(p,self.f.alt);self.timeout=True
        result=await execute(p,self.f.alt,self.f.store)
        self.assertIn('❌',result)
        self.assertFalse(self.f.current.sale['state']['payment_transactions'])
        self.assertFalse(self.f.current.sale['state']['loyalty_transactions'])
        await execute(p,self.f.alt,self.f.store)
        self.assertEqual(len(self.bonus_calls),1)

    def test_only_explicit_bonus_in_new_membership_report_is_applied(self):
        messages=[{'role':'user','content':'Комплекс 6 1/5 (+1 бонус )'}]
        self.assertEqual(apply_report_dates({'membership_purchase':True},messages)['membership_bonus_visits'],1)
        self.assertNotIn('membership_bonus_visits',apply_report_dates({'membership_purchase':False},messages))
        messages += [{'role':'user','content':'без бонуса'}]
        self.assertNotIn('membership_bonus_visits',apply_report_dates({'membership_purchase':True},messages))
