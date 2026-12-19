import json
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from altegio import AltegioError
from business_policy import BUSINESS_RULES
from executor import prepare_plan, execute
from membership_intent import resolve_membership_intent, apply_visit_rules
from rules import build_plan
from test_altegio import LOCATION
from test_membership_purchase import report
from test_rules import OYGUL, TODAY
import test_visit_checkout as checkout


class OwnerPolicyTests(unittest.TestCase):
    def test_exclusions_and_rule_ids(self):
        ids = [r['id'] for r in BUSINESS_RULES['rules']]
        self.assertEqual(len(ids), len(set(ids)))
        excluded = {1188295,1095098,1285968,1313023,1344725,1349845,1270080,1285969,1313025}
        for filename in ('locations.json', 'sheet_map.json', 'prepay_groups.json'):
            data = json.loads(Path(__file__).with_name(filename).read_text(encoding='utf-8'))
            for number in excluded:
                self.assertNotIn(str(number), json.dumps(data))

    def test_repeat_promo_keeps_price_for_pledge_and_purchase(self):
        for amount in (200000, 500000):
            raw = dict(OYGUL, pledge=amount, membership_price=1200000, total=550000+amount)
            for text in ('Повторно по акции', 'Повторная акция', 'Повторный клиент'):
                plan = build_plan(raw, TODAY)
                self.assertFalse(plan.questions, plan.questions)
                self.assertEqual(plan.membership_advance['promo_price'], 550000)
                apply_visit_rules(plan, raw, raw, [dict(role='user',content=text)])
                self.assertNotIn('promo_price', plan.membership_advance)
                self.assertEqual('purchase' in plan.membership_advance, amount == 500000)
                self.assertEqual(plan.membership_advance['service_payment'], 550000)

    def test_bot_question_does_not_change_new_promo(self):
        plan = build_plan(OYGUL, TODAY)
        apply_visit_rules(plan, OYGUL, OYGUL, [dict(role='assistant',content='Повторная акция?')])
        self.assertEqual(plan.membership_advance['promo_price'], 550000)


class ForcedSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = checkout.VisitCheckoutTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    async def plan(self, purchase=False):
        raw = report(membership_purchase=purchase, membership_session=1 if purchase else 3,
                     debt=500000, payments=[dict(method='cash', amount=100000)])
        with patch('membership_intent.client_loyalty', AsyncMock(return_value=dict(abonements=[], certificates=[]))):
            resolved = await resolve_membership_intent(raw, SimpleNamespace(id=10, client_id=20), self.fixture.alt)
        plan = build_plan(resolved, date(2026,12,4), LOCATION)
        self.assertFalse(plan.questions, plan.questions)
        plan.appointment_id, plan.client_id = 10, 20
        apply_visit_rules(plan, raw, resolved, [])
        return plan

    async def test_session_opens_below_threshold_with_card_and_cash(self):
        plan = await self.plan()
        await prepare_plan(plan, self.fixture.alt)
        self.assertTrue(plan.membership_purchase['nothing_to_redeem'])
        self.assertEqual(plan.execution_quote['purchase']['debt'], 500000)
        self.assertFalse(self.fixture.current.posts)

        result = await execute(plan, self.fixture.alt, self.fixture.store)
        self.assertNotIn('❌', result, result)
        self.assertEqual(self.fixture.current.remaining, 500000)
        self.assertEqual(self.fixture.current.member['united_balance'], 8)
        self.assertEqual(self.fixture.f.cards[0]['balance'], 0)
        writes = len(self.fixture.current.posts)
        await execute(plan, self.fixture.alt, self.fixture.store)
        self.assertEqual(len(self.fixture.current.posts), writes)

    async def test_recheck_stops_if_membership_appears(self):
        plan = await self.plan()
        for status in ('active', None):
            member = dict(id=199, status=dict(slug=status), united_balance_services_count=0)
            loyalty = dict(abonements=[member], certificates=self.fixture.f.cards)
            with patch('membership_purchase.client_loyalty', AsyncMock(return_value=loyalty)):
                with self.assertRaises(AltegioError):
                    await prepare_plan(plan, self.fixture.alt)
        self.assertFalse(self.fixture.current.posts)

    async def test_explicit_purchase_does_not_bypass_minimum(self):
        plan = await self.plan(True)
        with self.assertRaises(AltegioError):
            await prepare_plan(plan, self.fixture.alt)
        self.assertFalse(self.fixture.current.posts)
