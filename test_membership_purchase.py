import copy
import unittest
from datetime import date
from unittest.mock import patch, AsyncMock

from altegio import AltegioError
from executor import prepare_plan, execute
from rules import Step,build_plan
import test_closing as closing_fixture
from test_altegio import LOCATION
from test_rules import SYMBAT


def report(**updates):
    result = dict(SYMBAT, client='Тестовая Клиентка', time='09:00', report_date={'day': 2, 'month': 1, 'year': 2020},
                  membership_purchase=True, membership_visit=True, membership_type_name='Комплекс 6', membership_total_visits=9,
                  membership_session=1, debt=400000, payments=[{'method': 'transfer', 'amount': 200000}],
                  next_visit={'day': 2, 'month': 1, 'year': 2030, 'time': '09:00'})
    result.update(updates)
    return result


class PurchaseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f = closing_fixture.ClosingTests()
        self.f.setUp()
        self.alt, self.store = self.f.alt, self.f.store
        self.kind = {'id': 900, 'salon_group_id': 901, 'title': 'Комплекс 6 х9 700000', 'cost': 700000,
                     'is_united_balance': True, 'is_united_balance_unlimited': False, 'united_balance_services_count': 9,
                     'is_archived': False}
        self.product = {'good_id': 300, 'unit_id': 1, 'loyalty_abonement_type_id': 900, 'cost': 700000}
        self.cards = [{'id': 500, 'balance': 100000, 'number': 'private-cert', 'status_id': 2, 'status': {'id': 2, 'slug': 'active', 'title': 'Activated'},
                       'type': {'item_type_id': 0, 'is_multi': True}}]
        self.f.member.update(goods_transaction_id=200, united_balance=9)
        self.f.member['type'].update(id=900, united_balance_services_count=9)
        self.sold, self.doc = False, False
        self.doc_date = None
        self.remaining = 700000
        self.sale = {'state': {'items': [{'id': 200, 'good_id': 300, 'amount': 1, 'cost_to_pay_total': 700000}],
                               'payment_transactions': [], 'loyalty_transactions': [], 'deposit_holds': []}, 'payment_methods': []}
        self.mode = None
        self.patch = patch.object(self.alt, '_request', new=self.request)
        self.patch.start()
        # Historical separate-document flows remain tested for manual recovery only.
        # New production dispatch is covered by test_visit_checkout.
        async def legacy_prepare(appt,plan,*,preview=False):
            from membership_purchase import prepare_purchase
            return await prepare_purchase(self.alt,appt,plan,preview=preview)
        self.legacy_dispatch=patch.object(self.alt,'prepare_execution',new=legacy_prepare)
        self.legacy_dispatch.start()

    def tearDown(self):
        self.legacy_dispatch.stop()
        self.patch.stop()
        self.f.tearDown()

    def purchase_sale(self):
        self.sale['payment_methods'] = [
            {'slug': 'account', 'account_id': 91, 'account': {'is_cash': False}, 'is_applicable': True, 'is_partial_allowed': True, 'applicable_amount': self.remaining},
            {'slug': 'account', 'account_id': 90, 'account': {'is_cash': True}, 'is_applicable': True, 'is_partial_allowed': True, 'applicable_amount': self.remaining},
            {'slug': 'loyalty_certificate', 'loyalty_certificate_id': 500, 'is_applicable': self.cards[0]['balance'] > 0,
             'is_partial_allowed': True, 'applicable_amount': self.cards[0]['balance']}]
        return copy.deepcopy(self.sale)

    async def request(self, method, path, **kwargs):
        if method == 'GET':
            if path.endswith('/membership_types/search'):
                return {'data': [copy.deepcopy(self.kind)]}
            if path.endswith('/membership_types/900'):
                return {'data': dict(self.kind, attached_salon_ids=[LOCATION], balance_container={'links': [{'service': {'id': 40, 'is_category': False}}]})}
            if path.endswith('/products'):
                return {'data': [self.product]}
            if path == f'/storages/{LOCATION}':
                return {'data': [{'id': 600, 'for_sale': 1}]}
            if path == f'/accounts/{LOCATION}':
                return {'data': [{'id': 91, 'type_slug': 'cashless', 'is_acquiring': False},
                                 {'id': 90, 'type_slug': 'cash', 'is_acquiring': False}]}
            if path.endswith('/client/20/loyalty'):
                cards = copy.deepcopy(self.cards)
                if self.mode == 'hide_redeemed' and cards[0]['balance'] == 0:
                    if ('certificate_status_slugs[]', 'redeemed') in kwargs.get('params', []):
                        cards[0].update(status_id=3, status={'id': 3, 'slug': 'redeemed', 'title': 'Redeemed'})
                    else:
                        cards = []
                return {'data': {'abonements': [copy.deepcopy(self.f.member)] if self.sold else [], 'certificates': cards}}
            if '/generate_code/' in path:
                return {'data': {'code': 'test-number'}}
            if path == f'/storage_operations/documents/{LOCATION}/210':
                return {'data': {'id': 210, 'company_id': LOCATION, 'type_id': 1, 'storage_id': 600,
                                 'create_date': '2030-12-31 09:00:00' if self.mode == 'wrong_sale_date' else self.doc_date}}
            if path == f'/storage_operations/goods_transactions/{LOCATION}/200':
                return {'data': {'id': 200, 'document_id': 210, 'company_id': LOCATION, 'type_id': 1, 'client_id': 20,
                                 'good_id': 300, 'master_id': 30, 'storage_id': 600, 'cost': 700000,
                                 'amount': -1 if self.mode == 'legacy_negative_quantity' else 1}}
            if path.endswith('/sale/210'):
                return {'data': self.purchase_sale()}
            return await self.f.request(method, path, **kwargs)
        if '/storage_operations/' in path or path.endswith('/sale/210/payment'):
            self.f.posts.append((path, copy.deepcopy(kwargs.get('json'))))
            if path == f'/storage_operations/documents/{LOCATION}':
                self.doc = True
                self.doc_date = kwargs['json']['create_date']
                if self.mode == 'document_timeout':
                    raise TimeoutError()
                return {'data': {'id': 210}}
            if path == f'/storage_operations/goods_transactions/{LOCATION}':
                self.assertFalse(kwargs['json']['paid'])
                self.assertEqual(kwargs['json']['client_id'], 20)
                self.assertEqual(kwargs['json']['team_member_id'], 30)
                self.sold = True
                if self.mode == 'sale_timeout':
                    raise TimeoutError()
                return {'data': {'id': 200}}
            payment = kwargs['json']['payment']
            certificate = payment['method']['slug'] == 'loyalty_certificate'
            amount = payment['amount']
            transaction = {'id': 800 + len(self.f.posts), 'document_id': 210, 'sale_item_id': 200, 'amount': amount}
            if certificate:
                self.assertEqual(payment['number'], 'private-cert')
                transaction.update(type_id=8, loyalty_certificate_id=500 if self.mode != 'wrong_certificate_ledger' else 501)
                self.sale['state']['loyalty_transactions'].append(transaction)
                self.cards[0]['balance'] -= amount
            else:
                transaction['account_id'] = payment['method']['account_id']
                self.sale['state']['payment_transactions'].append(transaction)
            self.remaining -= amount
            if self.mode == ('certificate_timeout' if certificate else 'cash_timeout'):
                raise TimeoutError()
            return {'data': {}}
        return await self.f.request(method, path, **kwargs)

    async def prepared(self, **updates):
        plan = build_plan(report(**updates), date(2026, 11, 21), LOCATION)
        self.assertFalse(plan.questions)
        plan.appointment_id, plan.client_id = 10, 20
        # Replay a historical plan; fresh rules always construct visit-card checkout.
        ending=plan.steps[-2:]
        plan.steps=[Step('create_membership_document',''),Step('sell_membership',''),Step('pay_purchase_certificate','')]
        plan.steps += [Step('pay_purchase_account','',p) for p in plan.membership_purchase['payments']]
        plan.steps += [Step('pay_membership',''),*ending]
        await prepare_plan(plan, self.alt)
        self.assertEqual(self.f.posts, [])
        return plan

    async def test_full_installment_purchase_uses_certificate_then_transfer_then_one_session(self):
        plan = await self.prepared()
        day = date(2026, 11, 21)
        key = self.store.put(1, 1, 'отчёт покупки', plan, day)
        plan = self.store.claim(key, 1, 1, 'ok', day)
        original_comment = self.f.raw['comment']
        outcome = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', outcome, outcome)
        self.assertEqual(self.cards[0]['balance'], 0)
        self.assertEqual(self.remaining, 400000)
        self.assertEqual(self.f.member['united_balance'], 8)
        self.assertEqual(self.f.created['comment'], 'ост 8/9 долг 400000')
        self.assertEqual(self.f.raw['comment'], original_comment)
        self.assertEqual(self.f.raw['attendance'], 1)
        self.assertEqual(self.f.created['attendance'], 0)
        payments = [body['payment'] for path, body in self.f.posts if path.endswith('/payment')]
        self.assertEqual([p['method']['slug'] for p in payments], ['loyalty_certificate', 'account', 'loyalty_abonement'])
        self.assertEqual(self.store.db.execute('SELECT state FROM executions').fetchone()[0], 'done')
        self.assertNotIn('private-cert', str(plan.execution_quote))
        self.assertNotIn('private-cert', str(self.store.db.execute('SELECT body FROM execution_results').fetchall()))

    async def test_bought_membership_redemption_error_keeps_purchase_but_never_repeats_it(self):
        plan = await self.prepared()
        self.f.mode = 'wrong_membership_count'
        result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        self.assertEqual(self.remaining, 400000)
        self.assertEqual(self.cards[0]['balance'], 0)
        self.assertIsNone(self.f.created)
        count = len(self.f.posts)
        await execute(plan, self.alt, self.store)
        self.assertEqual(len(self.f.posts), count)

    async def test_changed_price_certificate_or_window_stops_before_any_writes(self):
        for mutation in ('price', 'certificate', 'window'):
            plan = await self.prepared()
            if mutation == 'price':
                self.kind['cost'] += 1
            elif mutation == 'certificate':
                self.cards[0]['balance'] += 1
            else:
                self.f.calendars = {30: {}}
            result = await execute(plan, self.alt, self.store)
            self.assertIn('Ничего', result)
            self.assertFalse(self.f.posts)
            self.kind['cost'], self.cards[0]['balance'], self.f.calendars = 700000, 100000, None

    async def test_unknown_document_sale_and_payment_outcomes_never_repeat(self):
        # Отдельные независимые журналы для каждого места сбоя.
        for mode in ('document_timeout', 'sale_timeout', 'certificate_timeout', 'cash_timeout', 'wrong_certificate_ledger'):
            with self.subTest(mode=mode):
                if mode != 'document_timeout':
                    self.tearDown()
                    self.setUp()
                plan = await self.prepared()
                self.mode = mode
                result = await execute(plan, self.alt, self.store)
                self.assertIn('❌', result)
                count = len(self.f.posts)
                await execute(plan, self.alt, self.store)
                self.assertEqual(len(self.f.posts), count)
                self.assertIsNone(self.f.created)
                self.assertEqual(self.store.db.execute('SELECT state FROM executions').fetchone()[0], 'needs_review')

    async def test_existing_same_type_is_never_sold_again(self):
        self.sold = True
        with self.assertRaises(AltegioError):
            await self.prepared()
        self.assertFalse(self.f.posts)

    async def test_full_cash_purchase_without_certificate(self):
        self.cards[0]['balance'] = 0
        plan = await self.prepared(debt=0, payments=[{'method': 'transfer', 'amount': 700000}])
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.f.created['comment'], 'ост 8/9')
        self.assertEqual(self.remaining, 0)

    async def test_missing_title_count_and_debt_are_resolved_from_price_and_visit(self):
        plan = await self.prepared(membership_type_name=None, membership_total_visits=None, membership_session=None,
                                   membership_price=700000, debt=None)
        self.assertEqual(plan.execution_quote['purchase']['total'], 9)
        self.assertEqual(plan.execution_quote['purchase']['debt'], 400000)
        self.assertIsNone(plan.reported_debt)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.f.created['comment'], 'ост 8/9 долг 400000')

    async def test_unknown_debt_spends_every_prepayment_certificate(self):
        # Owner 16.12.2026: with no membership yet, all valid certificates are this purchase's prepayment.
        self.cards.append(dict(self.cards[0], id=501, balance=200000, number='second-cert'))
        plan = await self.prepared(debt=None)
        offer = plan.execution_quote['purchase']
        self.assertEqual(offer['certificate']['amount'], 100000)
        self.assertEqual(offer['extra_certificates'], [{'id': 501, 'amount': 200000, 'before': 200000, 'number': 'second-cert', 'goods_transaction': None}])
        self.assertEqual(offer['debt'], 200000)
        self.assertFalse(self.f.posts)

    async def test_several_certificates_with_existing_membership_still_require_clarification(self):
        self.cards.append(dict(self.cards[0], id=501, balance=200000))
        self.f.member['type'].update(id=777)
        with patch('membership_purchase.client_loyalty', new=AsyncMock(return_value={'abonements': [self.f.member], 'certificates': self.cards})):
            with self.assertRaises(AltegioError):
                await self.prepared(debt=None)
        self.assertFalse(self.f.posts)

    async def test_new_membership_sale_always_uses_visit_date_and_verifies_it(self):
        plan = await self.prepared()
        self.assertEqual(plan.execution_quote['purchase']['sale_date'], '2020-01-02 09:00:00')
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.f.posts[0][1]['create_date'], '2020-01-02 09:00:00')

    async def test_wrong_date_returned_by_altegio_blocks_sale_and_payments(self):
        self.mode = 'wrong_sale_date'
        result = await execute(await self.prepared(), self.alt, self.store)
        self.assertIn('❌', result)
        self.assertEqual(len(self.f.posts), 1)
        self.assertFalse(self.sold)
        self.assertEqual(self.remaining, 700000)

    async def test_legacy_negative_quantity_is_also_verified_by_sale_document(self):
        self.mode = 'legacy_negative_quantity'
        result = await execute(await self.prepared(), self.alt, self.store)
        self.assertNotIn('❌', result, result)

    async def test_fully_used_certificate_is_verified_in_redeemed_list(self):
        self.mode = 'hide_redeemed'
        result = await execute(await self.prepared(), self.alt, self.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.cards[0]['balance'], 0)

    async def test_explicit_partial_certificate_with_split_cash_and_transfer(self):
        self.cards[0]['balance'] = 150000
        payments = [{'method': 'cash', 'amount': 150000}, {'method': 'transfer', 'amount': 50000}]
        plan = await self.prepared(certificate_used=100000, prepayment_left=50000, payments=payments)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.cards[0]['balance'], 50000)
        self.assertEqual(self.f.created['comment'], 'ост 8/9 долг 400000 пред 50000')
        self.assertEqual(self.remaining, 400000)

    async def test_bad_math_or_unclear_certificate_never_starts_sale(self):
        self.cards[0]['balance'] = 150000
        with self.assertRaises(AltegioError):
            await self.prepared()
        self.cards[0]['balance'] = 100000
        with self.assertRaises(AltegioError):
            await self.prepared(debt=420000)
        with self.assertRaises(AltegioError):
            await self.prepared(membership_price=800000)
        self.assertFalse(self.f.posts)

    async def test_rounded_price_and_debt_keep_catalog_price_and_use_certificate(self):
        # The master rounded: 100 000 certificate is snapped, catalog price kept, difference stays in debt.
        plan = await self.prepared(debt=397000)
        offer = plan.execution_quote['purchase']
        self.assertEqual(offer['certificate']['amount'], 100000)
        self.assertEqual(offer['debt'], 400000)
        self.cards[0]['balance'] = 100000
        plan = await self.prepared(membership_price=offer['price'] - 5000, debt=395000)
        self.assertEqual(plan.execution_quote['purchase']['price'], offer['price'])
        self.assertEqual(plan.execution_quote['purchase']['debt'], 400000)

    async def test_identifiers_persist_when_document_verification_fails(self):
        plan = await self.prepared()
        request = self.alt._request
        async def broken_read(method, path, **kwargs):
            if method == 'GET' and path == f'/storage_operations/documents/{LOCATION}/210':
                raise TimeoutError()
            return await request(method, path, **kwargs)
        with patch.object(self.alt, '_request', new=broken_read):
            result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        import json
        body = self.store.db.execute('SELECT body FROM execution_results WHERE step=1').fetchone()[0]
        self.assertEqual(json.loads(body), {'document': 210})

    async def test_status_changed_after_preflight_blocks_first_purchase_write(self):
        from membership_purchase import document
        await self.prepared()
        self.f.raw['attendance'] = 1
        with self.assertRaises(AltegioError):
            await document(self.alt, await self.alt.get_appointment(10))
        self.assertFalse(self.f.posts)

    async def paused_after_sale(self):
        plan = await self.prepared()
        day = date(2026, 11, 21)
        key = self.store.put(1, 1, 'подтверждённая покупка', plan, day)
        plan = self.store.claim(key, 1, 1, 'ok', day)
        with patch('membership_purchase.verify_created_membership', new=AsyncMock(side_effect=AltegioError('Остановка проверки продажи'))):
            result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        return key

    async def test_manual_recovery_verifies_then_resumes_without_reselling(self):
        key = await self.paused_after_sale()
        from purchase_recovery import recover_sold_membership
        before = list(self.f.posts)
        result = await recover_sold_membership(self.store, self.alt, key, 1, 1)
        self.assertEqual(result['membership'], 80)
        self.assertEqual(self.f.posts, before)
        self.assertEqual(self.store.db.execute('SELECT state FROM executions').fetchone()[0], 'needs_review')
        result = await recover_sold_membership(self.store, self.alt, key, 1, 1, apply=True)
        self.assertNotIn('❌', result, result)
        resumed = self.f.posts[len(before):]
        self.assertFalse(any('/storage_operations/' in path for path, body in resumed))
        self.assertEqual(self.remaining, 400000)
        self.assertEqual(self.f.member['united_balance'], 8)
        self.assertEqual(self.f.created['comment'], 'ост 8/9 долг 400000')
        with self.assertRaises(AltegioError):
            await recover_sold_membership(self.store, self.alt, key, 1, 1, apply=True)

    async def test_manual_recovery_rejects_changed_certificate_and_wrong_owner(self):
        key = await self.paused_after_sale()
        from purchase_recovery import recover_sold_membership
        before = list(self.f.posts)
        with self.assertRaises(AltegioError):
            await recover_sold_membership(self.store, self.alt, key, 2, 1, apply=True)
        self.cards[0]['balance'] -= 1
        with self.assertRaises(AltegioError):
            await recover_sold_membership(self.store, self.alt, key, 1, 1, apply=True)
        self.assertEqual(self.f.posts, before)

    async def test_manual_recovery_after_verified_certificate_never_pays_it_twice(self):
        import membership_purchase
        from purchase_recovery import recover_sold_membership
        self.mode = 'hide_redeemed'
        plan = await self.prepared()
        day = date(2026, 11, 21)
        key = self.store.put(1, 1, 'покупка после сертификата', plan, day)
        plan = self.store.claim(key, 1, 1, 'ok', day)
        original_pay = membership_purchase.pay
        async def interrupted(*args, **kwargs):
            await original_pay(*args, **kwargs)
            if kwargs.get('certificate'):
                raise AltegioError('Остановка после принятого сертификата')
        with patch('membership_purchase.pay', new=interrupted):
            result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        before = list(self.f.posts)
        audit = await recover_sold_membership(self.store, self.alt, key, 1, 1)
        self.assertEqual(audit['membership'], 80)
        self.assertEqual(self.f.posts, before)
        result = await recover_sold_membership(self.store, self.alt, key, 1, 1, apply=True)
        self.assertNotIn('❌', result, result)
        resumed = self.f.posts[len(before):]
        methods = [body['payment']['method']['slug'] for path, body in resumed if path.endswith('/payment')]
        self.assertEqual(methods, ['account', 'loyalty_abonement'])

    async def test_manual_recovery_after_uncertain_redemption_only_creates_booking(self):
        from purchase_recovery import recover_purchased_booking
        self.mode = 'hide_redeemed'
        self.f.mode = 'timeout_after_payment'
        plan = await self.prepared()
        day = date(2026, 11, 21)
        key = self.store.put(1, 1, 'покупка после первого сеанса', plan, day)
        plan = self.store.claim(key, 1, 1, 'ok', day)
        result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        self.assertEqual(self.f.member['united_balance'], 8)
        before = list(self.f.posts)
        audit = await recover_purchased_booking(self.store, self.alt, key, 1, 1)
        self.assertEqual(audit['balance'], '8/9')
        self.assertEqual(self.f.posts, before)
        result = await recover_purchased_booking(self.store, self.alt, key, 1, 1, apply=True)
        self.assertNotIn('❌', result, result)
        self.assertEqual(len(self.f.posts) - len(before), 1)
        self.assertTrue(self.f.posts[-1][0].endswith('/appointments'))
        self.assertEqual(self.f.created['comment'], 'ост 8/9 долг 400000')
        with self.assertRaises(AltegioError):
            await recover_purchased_booking(self.store, self.alt, key, 1, 1, apply=True)


class ProductPaginationTests(unittest.IsolatedAsyncioTestCase):
    async def test_products_are_not_limited_to_the_first_twenty_five(self):
        from membership_purchase import products_catalog
        from types import SimpleNamespace
        seen = []
        async def request(method, path, **kwargs):
            page = kwargs['params']['page']
            seen.append(page)
            self.assertEqual(kwargs['params']['count'], 100)
            return {'data': [{'good_id': index} for index in range(1, 101)] if page == 1 else [{'good_id': 12345}]}
        products = await products_catalog(SimpleNamespace(location_id=10, _request=request))
        self.assertEqual(products[-1]['good_id'], 12345)
        self.assertEqual(seen, [1, 2])


class PurchaseRulesTests(unittest.TestCase):
    def test_missing_metadata_can_be_resolved_but_missing_identity_is_not(self):
        plan = build_plan(report(), date(2026, 11, 21), LOCATION)
        self.assertFalse(plan.questions)
        self.assertIsNone(plan.membership_purchase['price'])
        for changes in ({'client': None}, {'membership_session': 2}):
            with self.subTest(changes=changes):
                plan = build_plan(report(**changes), date(2026, 11, 21), LOCATION)
                self.assertTrue(plan.questions)
                self.assertFalse(plan.steps)
        plan = build_plan(report(debt=None, membership_total_visits=None, membership_type_name=None, membership_price=700000), date(2026, 11, 22), LOCATION)
        self.assertFalse(plan.questions)
