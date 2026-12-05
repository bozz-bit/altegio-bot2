import unittest
from types import SimpleNamespace

from altegio import AltegioError
from financial_context import item_debt, financial_context


def purchase():
    return {"state": {"items": [{"id": 200, "cost_to_pay_total": 300000}, {"id": 201, "cost_to_pay_total": 500000}],
                      "payment_transactions": [{"id": 1, "sale_item_id": 200, "amount": 100000},
                                               {"id": 2, "sale_item_id": 201, "amount": 400000}],
                      "loyalty_transactions": [{"id": 3, "sale_item_id": 200, "amount": 200000, "type_id": 8, "loyalty_certificate_id": 500}]},
            "payment_methods": [{"slug": "account", "is_applicable": True, "applicable_amount": 100000}]}


class AccountingTests(unittest.TestCase):
    def test_debt_is_for_selected_item_not_whole_client(self):
        self.assertEqual(item_debt(purchase(), 200), (0, {500}))
        self.assertEqual(item_debt(purchase(), 201), (100000, set()))

    def test_ambiguous_allocation_or_server_total_mismatch_stops(self):
        for change in ("unallocated", "wrong_total"):
            sale = purchase()
            if change == "unallocated":
                sale["state"]["payment_transactions"][0]["sale_item_id"] = 0
            else:
                sale["payment_methods"][0]["applicable_amount"] = 0
            with self.subTest(change=change), self.assertRaises(AltegioError):
                item_debt(sale, 200)


class MultipleMembershipTests(unittest.IsolatedAsyncioTestCase):
    async def check(self, expected_debt=0, prepayment=200000, linked=True):
        sale = purchase()
        if not linked:
            sale["state"]["loyalty_transactions"][0].pop("loyalty_certificate_id")
        async def request(method, path, **kwargs):
            self.assertEqual(method, "GET")
            if path == "/locations/10/client/20/loyalty":
                return {"data": {"abonements": [{"id": 80, "goods_transaction_id": 200}, {"id": 81, "goods_transaction_id": 201}],
                                 "certificates": [{"id": 500, "balance": 200000}, {"id": 501, "balance": 900000}]}}
            if path.endswith("/200"):
                return {"data": {"id": 200, "company_id": 10, "client_id": 20, "document_id": 60}}
            if "/sale/" in path:
                return {"data": sale}
            raise AssertionError(path)
        alt = SimpleNamespace(location_id=10, _request=request)
        return await financial_context(alt, {"client": {"id": 20, "phone": "test"}}, 80, expected_debt, prepayment)

    async def test_other_membership_debt_and_unrelated_certificate_are_excluded(self):
        result = await self.check()
        self.assertEqual(result["debt"], 0)
        self.assertEqual(result["prepayment"], 200000)
        self.assertEqual(result["certificates"], [{"id": 500, "balance": "200000"}])

    async def test_total_client_debt_cannot_replace_exact_selected_membership_debt(self):
        result=await self.check(expected_debt=100000)
        self.assertEqual(result['debt'],0)

    async def test_unlinked_certificate_with_multiple_memberships_needs_clarification(self):
        with self.assertRaises(AltegioError):
            await self.check(linked=False)


class ExhaustedMembershipTests(unittest.IsolatedAsyncioTestCase):
    async def context(self,balance=0,status='wasted',identity=80):
        sale=purchase()
        async def request(method,path,**kw):
            self.assertEqual(method,'GET')
            if path=='/locations/10/client/20/loyalty':
                members=[]
                if ('abonement_status_slugs[]','wasted') in kw.get('params',[]):
                    members=[{'id':identity,'goods_transaction_id':200,'united_balance_services_count':balance,
                              'status':{'slug':status},'type':{'is_united_balance':True}}]
                return {'data':{'abonements':members,'certificates':[]}}
            if path.endswith('/200'):return {'data':{'id':200,'company_id':10,'client_id':20,'document_id':60}}
            if '/sale/' in path:return {'data':sale}
            raise AssertionError(path)
        return await financial_context(SimpleNamespace(location_id=10,_request=request),{'client':{'id':20}},80,None,None)

    async def test_exact_exhausted_member_keeps_verified_purchase_debt_without_writes(self):
        result=await self.context()
        self.assertEqual((result['membership'],result['debt'],result['purchase_item']),(80,0,200))

    async def test_nonzero_wrong_status_or_different_member_never_passes(self):
        for options in ({'balance':1},{'status':'expired'},{'identity':81}):
            with self.subTest(options=options),self.assertRaises(AltegioError):await self.context(**options)
