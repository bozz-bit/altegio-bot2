import unittest
from datetime import date

from altegio import AltegioError
from executor import prepare_plan,execute
from rules import build_plan
from test_altegio import LOCATION
import test_visit_checkout as checkout
from test_membership_purchase import report


class OpeningExceptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):self.f=checkout.VisitCheckoutTests();self.f.setUp()
    def tearDown(self):self.f.tearDown()

    def plan(self):
        p=build_plan(report(debt=500000,payments=[{'method':'cash','amount':100000}]),date(2026,12,4),LOCATION)
        self.assertFalse(p.questions,p.questions);p.appointment_id,p.client_id=10,20
        return p

    def approval(self):
        return {'location':LOCATION,'appointment':10,'client':20,'visit_date':'2020-01-02',
                'type':900,'price':700000,'paid':200000,'approval':'Owner explicitly approved this one below-threshold purchase'}

    async def test_only_explicit_exact_exception_allows_purchase_on_visit_and_keeps_debt(self):
        f=self.f;p=self.plan()
        with self.assertRaises(AltegioError):await prepare_plan(p,f.alt)
        self.assertFalse(f.current.posts)
        p.membership_purchase['opening_payment_override']=self.approval()
        await prepare_plan(p,f.alt)
        self.assertEqual(p.execution_quote['purchase']['opening_payment_override'],self.approval())
        result=await execute(p,f.alt,f.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(f.current.remaining,500000)
        self.assertEqual(f.current.member['united_balance'],8)
        self.assertEqual(f.f.cards[0]['balance'],0)
        self.assertEqual(sum(v['amount'] for v in f.current.sale['state']['payment_transactions']),100000)
        self.assertFalse(any('/storage_operations/documents' in path for path,_ in f.current.posts))
        count=len(f.current.posts);await execute(p,f.alt,f.store);self.assertEqual(len(f.current.posts),count)

    async def test_exception_cannot_be_reused_for_different_client_visit_type_price_or_paid_amount(self):
        for field,value in [('location',999),('appointment',11),('client',21),('visit_date','2020-01-03'),('type',901),('price',700001),('paid',200001)]:
            with self.subTest(field=field):
                p=self.plan();approval=self.approval();approval[field]=value
                p.membership_purchase['opening_payment_override']=approval
                with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
                self.assertFalse(self.f.current.posts)

    async def test_removing_exception_after_preview_stops_before_purchase_or_payment(self):
        p=self.plan();p.membership_purchase['opening_payment_override']=self.approval();await prepare_plan(p,self.f.alt)
        del p.membership_purchase['opening_payment_override']
        result=await execute(p,self.f.alt,self.f.store)
        self.assertIn('Ничего',result)
        self.assertFalse(self.f.current.posts)


if __name__=='__main__':unittest.main()
