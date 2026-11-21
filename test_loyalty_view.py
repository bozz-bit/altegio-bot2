import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from altegio import AltegioError
from loyalty_view import read_loyalty, is_loyalty_request, display_amount
from rules import build_plan
from test_rules import SYMBAT, TODAY


class LoyaltyTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_balances_read_without_codes_contacts_or_writes(self):
        expected = SimpleNamespace(id=1, client_id=2, client_name='Клиент')
        async def request(method, path, **kwargs):
            self.assertEqual(method, 'GET')
            self.assertEqual(kwargs['params'], {'location_id': 10, 'phone': 'private-phone'})
            if path == '/loyalty/memberships':
                return {'data': [{'id': 44, 'type': {'title': 'Комплекс', 'cost': 700000},
                                  'balance_string': '1/5', 'status': {'title': 'Активен'}}]}
            return {'data': [{'code': 'PRIVATE-CODE', 'balance': 200000,
                              'type': {'title': 'Подарочный'}, 'status': {'title': 'Активен'}}]}
        alt = SimpleNamespace(location_id=10, _raw_record=AsyncMock(return_value={'client': {'phone': 'private-phone'}}),
                              _appointment=lambda raw: expected, _request=request)
        result = await read_loyalty(alt, expected)
        self.assertIn('200 000', result)
        self.assertIn('1/5', result)
        self.assertIn('не сумма исторической покупки', result)
        self.assertNotIn('PRIVATE-CODE', result)
        self.assertNotIn('private-phone', result)

    async def test_changed_client_is_rejected_before_loyalty_read(self):
        alt = SimpleNamespace(_raw_record=AsyncMock(return_value={}),
                              _appointment=lambda raw: SimpleNamespace(client_id=3), _request=AsyncMock())
        with self.assertRaises(AltegioError):
            await read_loyalty(alt, SimpleNamespace(id=1, client_id=2))
        alt._request.assert_not_awaited()

    def test_commands_and_amounts(self):
        self.assertTrue(is_loyalty_request('Посмотри в лояльности клиента'))
        self.assertFalse(is_loyalty_request('По абонементу / 31 января'))
        self.assertEqual(display_amount(200000), '200 000')
        self.assertEqual(display_amount('200.50'), '200.5')
        self.assertEqual(display_amount(None), 'не указана')

    def test_new_membership_is_explicitly_unsupported_before_any_actions(self):
        plan = build_plan(dict(SYMBAT, membership_purchase=True), TODAY)
        self.assertEqual(plan.unsupported_operation, 'membership_purchase')
        self.assertFalse(plan.steps)
        self.assertFalse(plan.questions)
        self.assertIsNone(build_plan(SYMBAT, TODAY).unsupported_operation)
