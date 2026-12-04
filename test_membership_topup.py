import copy
import unittest
from datetime import date
from unittest.mock import patch

from altegio import AltegioError
from executor import execute, prepare_plan
from rules import Step,build_plan
from test_altegio import LOCATION
import test_closing as fixtures
from test_rules import SYMBAT


def report(**changes):
    result=dict(SYMBAT,client='Тестовая Клиентка',time='09:00',report_date={'day':2,'month':1,'year':2020},
                next_visit={'day':2,'month':1,'year':2030,'time':'09:00'},membership_topup=True,
                membership_type_name='Комплекс 1',membership_total_visits=7,membership_session=5,
                membership_price=700000,debt_before=600000,debt=300000,
                payments=[{'method':'cash','amount':100000},{'method':'transfer','amount':200000}],total=300000)
    result.update(changes)
    return result


class TopupTests(unittest.IsolatedAsyncioTestCase):
    async def test_rounded_paid_report_keeps_exact_small_debt_without_comment(self):
        plan=await self.prepared(payments=[{'method':'transfer','amount':599360}],total=599360,
                                 debt=0,debt_before=599360)
        self.assertEqual(plan.execution_quote['topup']['debt'],640)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.remaining,640)
        self.assertEqual(self.f.created['comment'],'ост 2/7')

    def setUp(self):
        self.f=fixtures.ClosingTests()
        self.f.setUp()
        self.alt,self.store=self.f.alt,self.f.store
        self.f.member.update(goods_transaction_id=200)
        self.f.member['type'].update(id=900,title='Комплекс 1 х7')
        self.transaction={'id':200,'document_id':210,'company_id':LOCATION,'client_id':20,
                          'type_id':1,'good_id':300,'amount':1,'cost':700000}
        self.remaining=600000
        self.sale={'state':{'items':[{'id':200,'good_id':300,'amount':1,'cost_to_pay_total':700000},
                                      {'id':201,'service_id':50,'amount':1,'cost_to_pay_total':100000}],
                            'payment_transactions':[{'id':400,'document_id':210,'sale_item_id':200,'account_id':90,'amount':100000}],
                            'loyalty_transactions':[{'id':401,'document_id':210,'sale_item_id':201,'type_id':9,'amount':100000}],
                            'deposit_holds':[]},'payment_methods':[]}
        self.mode=None
        self.mock=patch.object(self.alt,'_request',new=self.request)
        self.mock.start()
        async def legacy_prepare(appt,plan,*,preview=False):
            from membership_topup import prepare_topup
            return await prepare_topup(self.alt,appt,plan,preview=preview)
        self.legacy_dispatch=patch.object(self.alt,'prepare_execution',new=legacy_prepare)
        self.legacy_dispatch.start()

    def tearDown(self):
        self.legacy_dispatch.stop()
        self.mock.stop()
        self.f.tearDown()

    async def request(self,method,path,**kw):
        if method=='GET':
            if path.endswith('/client/20/loyalty'):
                members=[copy.deepcopy(self.f.member)]
                if self.mode=='another_membership':
                    members.append(dict(members[0],id=81,goods_transaction_id=205))
                return {'data':{'abonements':members,'certificates':[]}}
            if path.endswith('/goods_transactions/'+str(LOCATION)+'/200'):
                return {'data':copy.deepcopy(self.transaction)}
            if path.endswith('/sale/210'):
                sale=copy.deepcopy(self.sale)
                sale['payment_methods']=[{'slug':'account','account_id':account,'account':{'is_cash':cash},
                                          'is_applicable':True,'is_partial_allowed':True,'applicable_amount':self.remaining}
                                         for account,cash in ((90,True),(91,False))]
                if self.mode=='ambiguous_cash':
                    sale['payment_methods'].append(dict(sale['payment_methods'][0],account_id=92))
                return {'data':sale}
        if method=='POST' and path.endswith('/sale/210/payment'):
            body=copy.deepcopy(kw['json'])
            self.f.posts.append((path,body))
            payment=body['payment']
            row={'id':800+len(self.f.posts),'document_id':210,'sale_item_id':200,
                 'account_id':payment['method']['account_id'],'amount':payment['amount']}
            self.sale['state']['payment_transactions'].append(row)
            self.remaining-=payment['amount']
            if self.mode=='timeout' or (self.mode=='second_timeout' and len([p for p,_ in self.f.posts if p.endswith('/sale/210/payment')])==2):
                raise TimeoutError()
            if self.mode=='wrong_account':
                row['account_id']=999
            if self.mode=='wrong_item':
                row['sale_item_id']=201
            return {'data':{}}
        return await self.f.request(method,path,**kw)

    async def prepared(self,**changes):
        plan=build_plan(report(**changes),date(2026,12,4),LOCATION)
        self.assertFalse(plan.questions,plan.questions)
        plan.appointment_id,plan.client_id=10,20
        plan.steps=[Step('pay_membership_topup_account','',p) for p in plan.membership_topup['payments']]+[Step('pay_membership',''),*plan.steps[-2:]]
        await prepare_plan(plan,self.alt)
        self.assertFalse(self.f.posts)
        return plan

    async def test_split_topup_then_one_redemption_preserves_sale_and_comment(self):
        original=copy.deepcopy(self.sale)
        plan=await self.prepared()
        key=self.store.put(1,1,'доплата',plan,date(2026,12,4))
        plan=self.store.claim(key,1,1,'ok',date(2026,12,4))
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.remaining,300000)
        self.assertEqual(self.f.member['united_balance'],2)
        self.assertEqual(self.f.raw['attendance'],1)
        self.assertEqual(self.f.raw['comment'],'Текущий комментарий не менять')
        self.assertEqual(self.f.created['comment'],'ост 2/7 долг 300000')
        self.assertEqual(self.f.created['attendance'],0)
        self.assertEqual(self.sale['state']['items'],original['state']['items'])
        self.assertEqual([p[0] for p in self.f.posts[:3]],[f'/locations/{LOCATION}/sale/210/payment']*2+[f'/locations/{LOCATION}/sale/60/payment'])
        self.assertFalse(any('/storage_operations/' in path for path,_ in self.f.posts))
        self.assertEqual(self.store.db.execute('SELECT state FROM executions').fetchone()[0],'done')
        self.assertNotIn('test-number',str(plan.execution_quote))

    async def test_full_topup_comment_omits_zero_debt_and_never_repeats(self):
        plan=await self.prepared(payments=[{'method':'transfer','amount':600000}],total=600000,debt=0)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.f.created['comment'],'ост 2/7')
        count=len(self.f.posts)
        await execute(plan,self.alt,self.store)
        self.assertEqual(len(self.f.posts),count)

    async def test_changed_debt_after_preview_blocks_all_writes(self):
        plan=await self.prepared()
        self.sale['state']['payment_transactions'][0]['amount']+=1
        self.remaining-=1
        result=await execute(plan,self.alt,self.store)
        self.assertIn('Ничего',result)
        self.assertFalse(self.f.posts)

    async def test_unknown_post_wrong_account_and_allocation_never_retry(self):
        for mode in ('timeout','second_timeout','wrong_account','wrong_item'):
            with self.subTest(mode=mode):
                if mode!='timeout':
                    self.tearDown()
                    self.setUp()
                plan=await self.prepared()
                self.mode=mode
                result=await execute(plan,self.alt,self.store)
                self.assertIn('❌',result)
                self.assertEqual(self.store.db.execute('SELECT state FROM executions').fetchone()[0],'needs_review')
                count=len(self.f.posts)
                await execute(plan,self.alt,self.store)
                self.assertEqual(len(self.f.posts),count)
                self.assertEqual(self.f.member['united_balance'],3)
                self.assertIsNone(self.f.created)

    async def test_other_membership_is_not_charged_and_missing_debt_is_calculated(self):
        self.mode='another_membership'
        plan=await self.prepared(debt_before=None,debt=None,total=None)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(plan.execution_quote['topup']['membership'],80)
        self.assertEqual(self.f.created['comment'],'ост 2/7 долг 300000')

    async def test_same_type_ambiguity_and_missing_redemption_code_block_before_money(self):
        for mode in ('ambiguous_membership','missing_code'):
            with self.subTest(mode=mode):
                if mode=='ambiguous_membership':self.f.mode=mode
                else:
                    self.f.mode=None
                    self.f.member['number']=''
                with self.assertRaises(AltegioError):await self.prepared()
                self.assertFalse(self.f.posts)

    async def test_redemption_failure_keeps_paid_topup_but_prevents_repayment(self):
        plan=await self.prepared()
        self.f.mode='wrong_membership_count'
        result=await execute(plan,self.alt,self.store)
        self.assertIn('❌',result)
        self.assertEqual(self.remaining,300000)
        count=len(self.f.posts)
        await execute(plan,self.alt,self.store)
        self.assertEqual(len(self.f.posts),count)
        self.assertIsNone(self.f.created)

    async def test_wrong_owner_other_item_debt_ambiguous_cash_and_price_stop_before_money(self):
        for mode in ('owner','other_item','ambiguous_cash','price'):
            with self.subTest(mode=mode):
                if mode!='owner':
                    self.tearDown()
                    self.setUp()
                if mode=='owner':self.transaction['client_id']=999
                elif mode=='other_item':
                    self.sale['state']['loyalty_transactions']=[]
                    self.remaining+=100000
                elif mode=='price':self.transaction['cost']+=1
                else:self.mode=mode
                with self.assertRaises(AltegioError):
                    await self.prepared()
                self.assertFalse(self.f.posts)

    def test_arithmetic_and_mixed_operations_are_questions_with_no_steps(self):
        for changes in ({'total':1},
                        {'membership_purchase':True},{'deposit_used':100000}):
            with self.subTest(changes=changes):
                plan=build_plan(report(**changes),date(2026,12,4),LOCATION)
                self.assertTrue(plan.questions)
                self.assertEqual(plan.steps,[])
