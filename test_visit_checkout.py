"""Current-visit checkout, independently verified without any real API writes."""
import copy
import unittest
from datetime import date
from unittest.mock import patch

from altegio import AltegioError
from executor import prepare_plan,execute
from rules import build_plan
from test_altegio import LOCATION
import test_membership_purchase as legacy


class VisitCheckoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f=legacy.PurchaseTests()
        self.f.setUp()
        self.f.legacy_dispatch.stop()  # Exercise the production dispatcher.
        self.alt,self.store=self.f.alt,self.f.store
        self.current=self.f.f
        self.current.member['type']['title']='Комплекс 6 х9'
        self.created=[]
        self.source_member_paid=False
        self.sequence=1000
        self.mode=None
        self.patch=patch.object(self.alt,'_request',new=self.request)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.f.tearDown()

    def payload(self):
        a={'company_id':LOCATION,'client_id':20,'staff_id':30,'attendance':self.current.raw['attendance'],
           'attendance_status_slug':'arrived' if self.current.raw['attendance']==1 else 'confirmed',
           'external_id':'','date':'2020-01-02T09:00:00','duration':900,'comment':self.current.raw['comment'],
           'custom_color':'#ffffff','clients_count':1,'activity_id':0,'is_sale_bill_printed':False}
        refs={'attendance_service_items':[{'type':'attendance_service_item','id':'70'}],
              'attendance_good_items':[{'type':'attendance_good_item','id':str(p['item'])} for p in self.created],
              'resource_instances':[],'labels':[{'type':'label','id':'17'}],'custom_field_values':[],
              'comer':None,'duration_details':{'type':'duration_details','id':'10'},
              'client_notification_settings':{'type':'record_client_notification_settings','id':'10'}}
        included=[{'type':'attendance_service_item','id':'70','attributes':{'service_id':40,'quantity':1,'cost_per_unit':100000,'manual_cost':100000,'discount_percent':0},
                   'relationships':{'attendance_service_composite':{'data':None},'assistants':{'data':[]}}},
                  {'type':'label','id':'17','attributes':{'title':'Сохранить'}},
                  {'type':'duration_details','id':'10','attributes':{'technical_break_duration':0}},
                  {'type':'record_client_notification_settings','id':'10','attributes':{'sms_hours_before_visit':1,'email_hours_before_visit':12}}]
        included += [{'type':'attendance_good_item','id':str(p['item']),'attributes':{}} for p in self.created]
        if self.mode=='missing_relation':refs.pop('labels')
        return {'data':[{'type':'record','id':'10','attributes':a,'relationships':{k:{'data':v} for k,v in refs.items()}}],'included':included}

    def source_sale(self):
        sale=copy.deepcopy(self.current.sale)
        sale['payment_methods']=[{'slug':'account','is_applicable':True,'applicable_amount':self.current.remaining,
                                 'account_id':i,'account':{'is_cash':cash},'is_partial_allowed':True} for i,cash in ((90,True),(91,False))]
        if self.f.sold and not self.source_member_paid:
            sale['payment_methods'].append({'slug':'loyalty_abonement','is_applicable':True,'applicable_amount':100000,'applicable_count':1,
                                           'loyalty_abonement_id':80,'loyalty_abonement':copy.deepcopy(self.current.member)})
        for card in self.f.cards:
            sale['payment_methods'].append({'slug':'loyalty_certificate','is_applicable':card['balance']>0,'applicable_amount':card['balance'],
                                           'is_partial_allowed':True,'loyalty_certificate_id':card['id']})
        return sale

    async def request(self,method,path,**kw):
        if method=='GET':
            if path.endswith('/client/20/loyalty') and self.mode=='multi_member':
                result=await self.f.request(method,path,**kw)
                other=copy.deepcopy(result['data']['abonements'][0]);other['id']=81
                result['data']['abonements'].append(other)
                return result
            if path.endswith('/attendances/record_10/appointments'):
                return self.payload()
            if path.endswith('/sale/60'):
                return {'data':self.source_sale()}
            if path.endswith('/sale/210'):
                sale=self.f.purchase_sale()
                if self.mode in ('live_counter','changed_old_ledger'):
                    for row in sale['state']['loyalty_transactions']:
                        if row.get('loyalty_abonement'):
                            row['loyalty_abonement']['united_balance']=self.current.member['united_balance']
                    if self.mode=='changed_old_ledger' and self.source_member_paid:
                        sale['state']['payment_transactions'][0]['amount']+=1
                sale['payment_methods']=[m for m in sale['payment_methods'] if m['slug']=='account']
                sale['payment_methods'] += [{'slug':'loyalty_certificate','loyalty_certificate_id':c['id'],'is_applicable':c['balance']>0,
                                            'applicable_amount':c['balance'],'is_partial_allowed':True} for c in self.f.cards]
                return {'data':sale}
            if '/generate_code/' in path:
                return {'data':{'code':'private-'+path.rsplit('/',1)[1]}}
            if path.endswith('/gift_card_types/search'):
                return {'data':[{'id':501,'title':'100','balance':100000,'is_multi':True,'item_type_id':0,'expiration_type_id':0},
                                {'id':503,'title':'507','balance':507000,'is_multi':True,'item_type_id':0,'expiration_type_id':0},
                                {'id':502,'title':'200','balance':200000,'is_multi':True,'item_type_id':0,'expiration_type_id':0}]}
            if path.endswith('/products'):
                return {'data':[self.f.product,{'good_id':410,'unit_id':1,'cost':100000,'loyalty_certificate_type_id':501},
                                {'good_id':430,'unit_id':1,'cost':507000,'loyalty_certificate_type_id':503},
                                {'good_id':420,'unit_id':1,'cost':200000,'loyalty_certificate_type_id':502}]}
            if '/goods_transactions/' in path:
                identity=int(path.rsplit('/',1)[1])
                new=next((p for p in self.created if p['item']==identity),None)
                if new:
                    return {'data':{'id':identity,'document_id':60,'company_id':LOCATION,'client_id':20,'type_id':1,
                                     'good_id':new['product'],'amount':1,'cost':new['amount'],'master_id':30,'storage_id':600,
                                     'create_date':'2030-01-01 09:00:00' if self.mode=='wrong_sale_date' else '2020-01-02 09:00:00'}}
            return await self.f.request(method,path,**kw)
        if method=='POST' and path.endswith('/attendance/appointments'):
            self.current.posts.append((path,copy.deepcopy(kw['json'])))
            record=kw['json']['records'][0]
            self.assertEqual(record['comment'],self.current.raw['comment'])
            self.assertEqual(record['label_ids'],[17])
            self.assertEqual(record['date'],'2020-01-02T09:00:00')
            self.assertEqual(record['attendance_status'],self.current.raw['attendance'])
            self.assertNotIn('attendance_status_slug',record)
            self.assertEqual(record['client_notification_settings'],{'sms_hours_before_visit':1,'email_hours_before_visit':12})
            self.assertFalse(record['is_instant_sms_notification_required'])
            for line in record['attendance_good_items']:
                item=9000+len(self.created)
                product,amount=line['good_id'],line['manual_cost']
                self.created.append({'item':item,'product':product,'amount':amount})
                self.current.sale['state']['items'].append({'id':item,'good_id':product,'amount':1,'cost_to_pay_total':amount})
                if self.mode=='reprice':self.current.sale['state']['items'][-1]['cost_to_pay_total']-=1
                self.current.remaining+=amount
                if product==300:
                    self.f.sold=True
                    self.current.member.update(goods_transaction_id=item,united_balance=9,number=line['number'])
                else:
                    self.f.cards.append({'id':item+100,'goods_transaction_id':item,'number':line['number'],'balance':amount,
                                         'status':{'id':2,'slug':'active'},'type':{'id':{410:501,420:502,430:503}[product],'item_type_id':0,'is_multi':True}})
            if self.mode=='add_timeout':raise TimeoutError()
            return self.payload()
        if method=='POST' and path.endswith('/payment'):
            self.current.posts.append((path,copy.deepcopy(kw['json'])))
            payment=kw['json']['payment']
            method=payment['method']
            target=self.current.sale if path.endswith('/sale/60/payment') else self.f.sale
            doc=60 if target is self.current.sale else 210
            if method['slug']=='loyalty_abonement':
                self.current.member['united_balance']-=1
                self.sequence+=1
                target['state']['loyalty_transactions'].append({'id':self.sequence,'document_id':60,'sale_item_id':70,'sale_item_type':'service',
                    'type_id':9,'amount':100000,'operation_id':777,'loyalty_abonement_id':80,'loyalty_abonement':copy.deepcopy(self.current.member)})
                self.current.remaining-=100000
                self.source_member_paid=True
            else:
                amount=payment['amount']
                remaining=amount
                for item in target['state']['items']:
                    already=sum(r['amount'] for key in ('payment_transactions','loyalty_transactions') for r in target['state'][key] if r.get('sale_item_id')==item['id'])
                    applied=min(item['cost_to_pay_total']-already,remaining)
                    if applied<=0:continue
                    self.sequence+=1
                    row={'id':self.sequence,'document_id':doc,'sale_item_id':item['id'],'amount':applied}
                    if method['slug']=='account':
                        row['account_id']=method['account_id']
                        target['state']['payment_transactions'].append(row)
                    else:
                        row.update(type_id=8,loyalty_certificate_id=method['loyalty_certificate_id'])
                        target['state']['loyalty_transactions'].append(row)
                    remaining-=applied
                    if not remaining:break
                self.assertEqual(remaining,0)
                if method['slug']=='loyalty_certificate':
                    card=next(c for c in self.f.cards if c['id']==method['loyalty_certificate_id'])
                    self.assertEqual(payment['number'],card['number'])
                    card['balance']-=amount
                if doc==60:self.current.remaining-=amount
                else:self.f.remaining-=amount
            if self.mode=='payment_timeout':raise TimeoutError()
            return {'data':{}}
        if method=='POST' and '/storage_operations/' in path:
            raise AssertionError('Standalone inventory sale must not be used')
        return await self.f.request(method,path,**kw)

    async def prepared(self,topup=False,**updates):
        report=legacy.report()
        if topup:
            self.f.sold=True
            self.current.member['united_balance']=3
            self.f.remaining=600000
            self.f.sale['state']['payment_transactions']=[{'id':400,'document_id':210,'sale_item_id':200,'amount':100000,'account_id':90}]
            if self.mode in ('live_counter','changed_old_ledger'):
                self.f.sale['state']['loyalty_transactions']=[{'id':401,'document_id':210,'sale_item_id':200,'amount':0,
                    'type_id':9,'loyalty_abonement':{'id':80,'is_united_balance':True,'united_balance':3}}]
            report.update(membership_purchase=False,membership_topup=True,membership_session=7,membership_price=700000,
                          debt_before=600000,debt=300000,payments=[{'method':'cash','amount':100000},{'method':'transfer','amount':200000}])
            if 'debt_before' in updates:
                self.f.remaining=updates['debt_before']
                self.f.sale['state']['payment_transactions'][0]['amount']=700000-updates['debt_before']
        report.update(updates)
        plan=build_plan(report,date(2026,12,4),LOCATION)
        self.assertFalse(plan.questions,plan.questions)
        plan.appointment_id,plan.client_id=10,20
        await prepare_plan(plan,self.alt)
        self.assertFalse(self.current.posts)
        return plan

    async def test_overpayment_507000_pays_506700_and_keeps_300_on_certificate(self):
        self.f.cards[0]['balance']=0
        plan=await self.prepared(topup=True,debt_before=506700,debt=0,
                                 payments=[{'method':'transfer','amount':507000}],total=507000)
        self.assertEqual(plan.execution_quote['topup']['excess'],300)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertIn('Переплата 300',result)
        self.assertEqual(self.f.remaining,0)
        self.assertEqual(self.current.remaining,0)
        self.assertEqual(sum(c['balance'] for c in self.f.cards),300)
        self.assertEqual(self.current.created['comment'],'ост 2/9')
        self.assertNotIn('Предоплата клиента',result)
        self.assertEqual(sum(p['amount'] for p in self.current.sale['state']['payment_transactions']),507000)
        self.assertEqual(sum(p['amount'] for p in self.f.sale['state']['loyalty_transactions']),506700)
        count=len(self.current.posts)
        await execute(plan,self.alt,self.store)
        self.assertEqual(len(self.current.posts),count)

    async def test_overpayment_with_split_cash_and_transfer_preserves_existing_prepayment(self):
        plan=await self.prepared(topup=True,debt_before=299700,debt=0,
                                 payments=[{'method':'cash','amount':100000},{'method':'transfer','amount':200000}],
                                 prepayment_left=100000,total=300000)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.current.created['comment'],'ост 2/9 пред 100000')
        self.assertEqual(sum(c['balance'] for c in self.f.cards),100300)

    async def test_overpayment_still_rejects_wrong_meaningful_prepayment_before_writes(self):
        for updates in ({'debt':0,'prepayment_left':10000},):
            with self.subTest(updates=updates),self.assertRaises((AltegioError,AssertionError)):
                await self.prepared(topup=True,debt_before=506700,payments=[{'method':'transfer','amount':507000}],**updates)
            self.assertFalse(self.current.posts)

    async def test_overpayment_ignores_rounded_debt_and_small_reported_prepayment(self):
        plan=await self.prepared(topup=True,debt_before=506700,debt=1,prepayment_left=999,
                                 payments=[{'method':'transfer','amount':507000}])
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.current.created['comment'],'ост 2/9')
        self.assertEqual(sum(c['balance'] for c in self.f.cards),100300)

    async def test_multiple_memberships_keep_unspent_cards_and_exclude_unrelated_balance(self):
        self.mode='multi_member'
        plan=await self.prepared(topup=True,debt_before=50000,debt=0,prepayment_left=250000,
                                 payments=[{'method':'transfer','amount':300000}],total=300000)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.current.created['comment'],'ост 2/9 пред 250000')
        self.assertEqual(self.f.cards[0]['balance'],100000)
        self.assertEqual(sorted(c['balance'] for c in self.f.cards[1:]),[100000,150000])

    async def test_new_membership_and_all_payments_are_on_the_current_visit(self):
        plan=await self.prepared()
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertNotIn('{balance}',result)
        self.assertEqual(self.current.remaining,400000)
        self.assertEqual(self.current.member['goods_transaction_id'],9000)
        self.assertEqual(self.current.member['united_balance'],8)
        self.assertEqual(self.current.created['comment'],'ост 8/9 долг 400000')
        self.assertEqual(self.current.raw['attendance'],1)
        self.assertTrue(all('/sale/60/payment' in path for path,_ in self.current.posts if path.endswith('/payment')))
        self.assertFalse(any('/storage_operations/' in path for path,_ in self.current.posts))

    async def test_new_membership_paid_by_two_whole_certificates_and_no_money_today(self):
        # Owner 16.12.2026 (Мафтуна, Чиланзар): 100 000 + 200 000 prepayment cards open the membership, nothing paid today.
        self.f.cards.append(dict(self.f.cards[0],id=501,balance=200000,number='second-cert'))
        plan=await self.prepared(payments=[],debt=400000,certificate_used=300000)
        self.assertEqual(plan.execution_quote['purchase']['extra_certificates'][0]['id'],501)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.current.remaining,400000)
        self.assertEqual([c['balance'] for c in self.f.cards[:2]],[0,0])
        self.assertEqual(self.current.member['united_balance'],8)
        self.assertEqual(self.current.created['comment'],'ост 8/9 долг 400000')
        certificate_posts=[body['payment']['method'].get('loyalty_certificate_id') for path,body in self.current.posts
                           if path.endswith('/sale/60/payment') and body['payment']['method']['slug']=='loyalty_certificate']
        self.assertEqual(certificate_posts,[500,501])

    async def test_old_membership_topup_records_cash_here_and_only_certificates_on_old_sale(self):
        plan=await self.prepared(topup=True)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.current.remaining,0)
        self.assertEqual(self.f.remaining,300000)
        self.assertEqual(self.current.member['united_balance'],2)
        self.assertEqual(self.current.created['comment'],'ост 2/9 долг 300000')
        source_cash=self.current.sale['state']['payment_transactions']
        self.assertEqual(sum(r['amount'] for r in source_cash),300000)
        self.assertEqual(len(self.f.sale['state']['payment_transactions']),1)  # Only the historical cash receipt.
        self.assertEqual(sum(c['balance'] for c in self.f.cards if c['id']>=9000),0)
        self.assertTrue(all(body['payment']['method']['slug']=='loyalty_certificate' for path,body in self.current.posts if path.endswith('/sale/210/payment')))

    async def test_uncertain_visit_save_or_payment_is_never_repeated(self):
        for mode in ('add_timeout','payment_timeout'):
            with self.subTest(mode=mode):
                if mode=='payment_timeout':self.tearDown();self.setUp()
                plan=await self.prepared()
                self.mode=mode
                result=await execute(plan,self.alt,self.store)
                self.assertIn('❌',result)
                count=len(self.current.posts)
                await execute(plan,self.alt,self.store)
                self.assertEqual(len(self.current.posts),count)
                self.assertIsNone(self.current.created)

    async def test_missing_snapshot_or_changed_card_stops_before_writes(self):
        self.mode='missing_relation'
        with self.assertRaises(AltegioError):await self.prepared()
        self.assertFalse(self.current.posts)
        self.mode=None
        plan=await self.prepared()
        self.current.raw['comment']='Изменено вручную'
        result=await execute(plan,self.alt,self.store)
        self.assertIn('Ничего',result)
        self.assertFalse(self.current.posts)

    async def test_old_ledger_live_counter_changes_only_by_the_verified_redemption(self):
        self.mode='live_counter'
        plan=await self.prepared(topup=True)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.f.remaining,300000)
        self.assertEqual(self.current.member['united_balance'],2)

    async def test_other_old_ledger_changes_stop_before_receiving_money(self):
        self.mode='changed_old_ledger'
        plan=await self.prepared(topup=True)
        result=await execute(plan,self.alt,self.store)
        self.assertIn('❌',result)
        self.assertFalse(any(body.get('payment',{}).get('method',{}).get('slug')=='account' for _,body in self.current.posts))

    async def test_repriced_goods_and_wrong_sale_date_stop_before_any_payment(self):
        for mode in ('reprice','wrong_sale_date'):
            with self.subTest(mode=mode):
                if mode=='wrong_sale_date':self.tearDown();self.setUp()
                plan=await self.prepared()
                self.mode=mode
                result=await execute(plan,self.alt,self.store)
                self.assertIn('❌',result)
                self.assertFalse(any(path.endswith('/payment') for path,_ in self.current.posts))
                self.assertIsNone(self.current.created)

    async def test_legacy_standalone_quote_is_rejected_by_production_dispatch(self):
        plan=await self.prepared()
        plan.execution_quote.pop('visit_checkout')
        plan.execution_quote['version']=3
        result=await execute(plan,self.alt,self.store)
        self.assertIn('Ничего',result)
        self.assertFalse(self.current.posts)
