import copy,unittest
from unittest.mock import patch
from executor import prepare_plan,execute
from altegio import AltegioError
import test_closing as closing

class CertificatePrepaymentTests(unittest.IsolatedAsyncioTestCase):
    async def run_case(self,wrong_source=False):
        f=closing.ClosingTests();f.setUp()
        card={'id':500,'number':'private-test','balance':60000,'status':{'slug':'active','id':2},'type':{'item_type_id':0,'is_multi':True}}
        f.certificates=[card];request=f.request
        async def transport(method,path,**kw):
            if method=='POST' and kw.get('json',{}).get('payment',{}).get('method',{}).get('slug')=='loyalty_certificate':
                p=kw['json']['payment'];self.assertEqual(p['number'],card['number'])
                f.posts.append((path,copy.deepcopy(kw['json'])))
                f.sale['state']['loyalty_transactions'].append({'id':900,'document_id':60,'sale_item_id':70,'type_id':8,'loyalty_certificate_id':501 if wrong_source else 500,'amount':p['amount']})
                card['balance']-=p['amount'];f.remaining-=p['amount']
                return {'data':{}}
            result=await request(method,path,**kw)
            if method=='GET' and path.endswith('/sale/60'):
                result['data']['payment_methods']=[m for m in result['data']['payment_methods'] if m['slug']!='deposit']
                result['data']['payment_methods'].append({'slug':'loyalty_certificate','loyalty_certificate_id':500,'is_applicable':card['balance']>0,'applicable_amount':card['balance'],'is_partial_allowed':True})
            return result
        try:
            with patch.object(f.alt,'_request',new=transport):
                p=f.plan('deposit',deposit_used=60000,payments=[{'method':'cash','amount':40000}],total=40000)
                await prepare_plan(p,f.alt)
                result=await execute(p,f.alt,f.store)
                if wrong_source:self.assertIn('❌',result)
                else:self.assertNotIn('❌',result,result);self.assertEqual(card['balance'],0);self.assertEqual(f.remaining,0)
                count=len(f.posts);await execute(p,f.alt,f.store);self.assertEqual(len(f.posts),count)
        finally:f.tearDown()

    async def test_certificate_prepayment_and_cash_are_verified_once(self):await self.run_case()
    async def test_wrong_certificate_ledger_stops_and_cannot_be_repeated(self):await self.run_case(True)

    async def test_several_certificates_are_never_chosen_by_guess(self):
        f=closing.ClosingTests();f.setUp();request=f.request
        async def transport(method,path,**kw):
            result=await request(method,path,**kw)
            if method=='GET' and path.endswith('/sale/60'):
                result['data']['payment_methods']=[m for m in result['data']['payment_methods'] if m['slug']!='deposit']
                result['data']['payment_methods'] += [{'slug':'loyalty_certificate','loyalty_certificate_id':i,'is_applicable':True,'applicable_amount':100000} for i in (500,501)]
            return result
        try:
            with patch.object(f.alt,'_request',new=transport),self.assertRaises(AltegioError):await prepare_plan(f.plan('deposit'),f.alt)
            self.assertFalse(f.posts)
        finally:f.tearDown()
