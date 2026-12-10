import copy
import unittest
from unittest.mock import patch,AsyncMock

from altegio import AltegioError
from executor import prepare_plan,execute
import test_closing as closing


class OperatorClosingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=closing.ClosingTests();self.f.setUp()

    def tearDown(self):self.f.tearDown()

    def partial(self):
        p=self.f.plan('cash')
        p.steps[0].args['amount']=60000
        p.steps[0].text='Оплата услуги: наличные 60000'
        p.steps[-1].args['comment_template']='долг 40000'
        p.approved_service_debt={
            'location':self.f.alt.location_id,'appointment':10,'client':20,
            'visit_date':p.visit_date.isoformat(),'service_total':100000,
            'amount':40000,'approval':'Owner explicitly approved partial payment and debt'}
        return p

    async def test_partial_payment_keeps_exact_approved_debt_and_is_never_repeated(self):
        f=self.f;p=self.partial();await prepare_plan(p,f.alt)
        self.assertFalse(f.posts)
        self.assertEqual(p.execution_quote['service_debt']['amount'],40000)
        result=await execute(p,f.alt,f.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(f.remaining,40000)
        self.assertEqual(f.raw['attendance'],1)
        self.assertEqual(f.raw['comment'],'Текущий комментарий не менять')
        self.assertEqual(f.created['comment'],'долг 40000')
        self.assertEqual(sum(t['amount'] for t in f.sale['state']['payment_transactions']),60000)
        self.assertFalse(f.sale['state']['loyalty_transactions'])
        count=len(f.posts);await execute(p,f.alt,f.store);self.assertEqual(len(f.posts),count)

    async def test_unapproved_partial_payment_still_stops_before_writes(self):
        p=self.partial();p.approved_service_debt=None
        with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
        self.assertFalse(self.f.posts)

    async def test_approval_cannot_be_reused_for_another_visit_or_changed_total(self):
        for field,value in [('appointment',11),('client',21),('location',999),('visit_date','2020-01-03'),('service_total',110000),('amount',30000)]:
            with self.subTest(field=field):
                p=self.partial();p.approved_service_debt[field]=value
                with self.assertRaises(AltegioError):await prepare_plan(p,self.f.alt)
                self.assertFalse(self.f.posts)

    async def test_changed_approval_after_preview_cannot_change_payment(self):
        p=self.partial();await prepare_plan(p,self.f.alt)
        p.approved_service_debt['amount']=30000
        result=await execute(p,self.f.alt,self.f.store)
        self.assertIn('Ничего не изменено',result)
        self.assertFalse(self.f.posts)

    async def test_selected_certificate_only_is_debited(self):
        f=self.f
        cards=[{'id':i,'number':f'private-test-{i}','balance':100000,'status':{'slug':'active','id':2},'type':{'item_type_id':0,'is_multi':True}} for i in (500,501)]
        f.certificates=cards;request=f.request
        async def transport(method,path,**kw):
            if method=='POST' and kw.get('json',{}).get('payment',{}).get('method',{}).get('slug')=='loyalty_certificate':
                payment=kw['json']['payment'];key=payment['method']['loyalty_certificate_id']
                self.assertEqual(key,500)
                f.posts.append((path,copy.deepcopy(kw['json'])))
                f.sale['state']['loyalty_transactions'].append({'id':900,'document_id':60,'sale_item_id':70,'type_id':8,'loyalty_certificate_id':key,'amount':payment['amount']})
                next(c for c in cards if c['id']==key)['balance']-=payment['amount'];f.remaining-=payment['amount']
                return {'data':{}}
            result=await request(method,path,**kw)
            if method=='GET' and path.endswith('/sale/60'):
                result['data']['payment_methods']=[m for m in result['data']['payment_methods'] if m['slug']!='deposit']
                result['data']['payment_methods'] += [{'slug':'loyalty_certificate','loyalty_certificate_id':c['id'],'is_applicable':c['balance']>0,'applicable_amount':c['balance'],'is_partial_allowed':True} for c in cards]
            return result
        with patch.object(f.alt,'_request',new=transport):
            p=f.plan('deposit',deposit_used=60000,payments=[{'method':'cash','amount':40000}],total=40000)
            p.selected_certificate_id=999
            with self.assertRaises(AltegioError):await prepare_plan(p,f.alt)
            self.assertFalse(f.posts)
            p.selected_certificate_id=500;await prepare_plan(p,f.alt)
            result=await execute(p,f.alt,f.store)
            self.assertNotIn('❌',result,result)
            self.assertEqual([c['balance'] for c in cards],[40000,100000])
            self.assertEqual(f.remaining,0)

    async def test_operator_next_service_ids_use_full_duration_and_reject_duplicates(self):
        f=self.f;p=f.plan('cash');original=await f.alt._booking_services([40],None)
        selected=[dict(original[0],id=i,staff={30:300,31:300,99:300}) for i in (41,42)]
        book=AsyncMock(return_value=selected)
        with patch.object(f.alt,'_booking_services',new=book):
            p.selected_next_service_ids=[41,42]
            p.steps[-1].args['auto_time']=True
            await prepare_plan(p,f.alt)
            self.assertIn('выбранные обычные услуги',p.steps[-1].text)
            book.assert_awaited_once_with([41,42],None)
            self.assertEqual(p.execution_quote['next']['duration'],600)
            self.assertEqual([r['id'] for r in p.execution_quote['next']['services']],[41,42])
            p.selected_next_service_ids=[41,41]
            with self.assertRaises(AltegioError):await prepare_plan(p,f.alt)
            self.assertFalse(f.posts)


if __name__=='__main__':unittest.main()
