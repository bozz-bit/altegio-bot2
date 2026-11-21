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
            self.assertEqual(path, '/locations/10/client/2/loyalty')
            self.assertNotIn('phone', kwargs.get('params', {}))
            return {'data': {'abonements': [{'id': 44, 'type': {'title': 'Комплекс', 'cost': 700000},
                                             'balance_string': '1/5', 'status': {'title': 'Активен'}}],
                             'certificates': [{'id': 45, 'code': 'PRIVATE-CODE', 'balance': 200000,
                                               'type': {'title': 'Подарочный'}, 'status': {'title': 'Активен'}}]}}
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

    async def test_empty_memberships_do_not_hide_existing_certificate(self):
        expected = SimpleNamespace(id=1, client_id=2, client_name='Клиент')
        alt = SimpleNamespace(location_id=10, _raw_record=AsyncMock(return_value={'client': {'phone': '+998000000000'}}),
                              _appointment=lambda raw: expected,
                              _request=AsyncMock(return_value={'data': {'abonements': [], 'certificates': [{'id': 45, 'balance': 421400}]}}))
        result = await read_loyalty(alt, expected)
        self.assertIn('421 400', result)
        self.assertNotIn('Сертификатов не найдено', result)
        alt._request.assert_awaited_once_with('GET', '/locations/10/client/2/loyalty')

    async def test_malformed_summary_or_api_denial_is_not_a_false_empty_list(self):
        from loyalty_data import client_loyalty
        for payload in ({}, {'abonements': []}, {'abonements': [], 'certificates': [None]},
                        {'abonements': [{'id': 1}, {'id': 1}], 'certificates': []}):
            with self.subTest(payload=payload), self.assertRaises(AltegioError):
                await client_loyalty(SimpleNamespace(location_id=10, _request=AsyncMock(return_value={'data': payload})), 2)
        with self.assertRaises(AltegioError):
            await client_loyalty(SimpleNamespace(location_id=10, _request=AsyncMock(side_effect=AltegioError('403'))), 2)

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
