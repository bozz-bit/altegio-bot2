import copy
import sqlite3
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from altegio import AltegioError
from visit_addons import addon_title, ensure_addons, missing, split_addons, with_addons
from visit_flow import bind_report

PROMO = {'id': 40, 'name': 'Акция Бикини полностью за 200000сум', 'price': 200000}


class AddonTests(unittest.IsolatedAsyncioTestCase):
    def test_shaving_is_split_and_promo_still_bound(self):
        self.assertEqual(addon_title('Услуга бритвы'), 'Бритье')
        self.assertEqual(addon_title('бритьё'), 'Бритье')
        self.assertEqual(addon_title('Станок'), 'Станок')
        self.assertEqual(addon_title('бритва', 5000), 'Станок')
        self.assertEqual(addon_title('Услуга бритвы', 40000), 'Бритье')
        self.assertEqual(addon_title('бритье', 5000), 'Бритье')
        self.assertIsNone(addon_title('Бритье + станок'))
        self.assertIsNone(addon_title('Бикини полностью'))
        parsed = {'client': 'Машрабова Мубина', 'time': '09:00', 'promo': True, 'questions': [],
                  'main_services': [{'name': 'По акции', 'price': 200000}, {'name': 'Услуга бритвы', 'price': 40000}]}
        appt = NS(client_name='Машрабова Мубина', dt=datetime(2026, 12, 8, 9), services=[dict(PROMO)])
        rest, addons = split_addons(parsed)
        self.assertEqual(addons, [{'name': 'Бритье', 'price': 40000}])
        self.assertEqual(len(parsed['main_services']), 2)  # the cached parse is not mutated
        bound = with_addons(bind_report(rest, appt), addons)
        self.assertEqual(bound['main_services'], [{'name': PROMO['name'], 'price': 200000}, {'name': 'Бритье', 'price': 40000}])
        self.assertEqual(missing(appt, addons), addons)
        appt.services.append({'id': 41, 'name': 'Бритье', 'price': 40000})
        self.assertEqual(missing(appt, addons), [])

    def test_unpriced_shaving_is_not_an_addon(self):
        _, addons = split_addons({'main_services': [{'name': 'бритье', 'price': None}]})
        self.assertEqual(addons, [])

    async def test_added_once_and_unknown_write_is_never_repeated(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                db = sqlite3.connect(':memory:')
                store = NS(db=db)
                ap = NS(id=10, client_id=20, team_member_id=30, services=[dict(PROMO)])
                record = {'comment': '', 'attendance_service_items': [dict(id=70, service_id=40, quantity=1, cost_per_unit=200000,
                                                                         manual_cost=200000, discount_percent=0, composite_service_id=None)]}
                raw = {'documents': [{'id': 60, 'type_id': 7, 'record_id': 10, 'company_id': 1}]}
                sale = {'state': {'payment_transactions': [], 'loyalty_transactions': []}}
                posts = []

                async def request(method, path, **kw):
                    if method == 'GET':
                        return {'data': [{'id': '12225983', 'attributes': {'title': 'Бритье'}},
                                         {'id': '5', 'attributes': {'title': 'Бикини'}}]}
                    posts.append(kw['json'])
                    record.update(copy.deepcopy(kw['json']['records'][0]))
                    ap.services.append({'id': 12225983, 'name': 'Бритье', 'price': 40000})
                    if timeout:
                        raise TimeoutError()

                alt = NS(location_id=1, get_appointment=AsyncMock(side_effect=lambda key: copy.deepcopy(ap)),
                         validate_actionable=AsyncMock(side_effect=lambda a: a), _raw_record=AsyncMock(return_value=raw),
                         _sale=AsyncMock(side_effect=lambda key: copy.deepcopy(sale)), _request=AsyncMock(side_effect=request))
                addons = [{'name': 'Бритье', 'price': 40000}]
                with patch('visit_addons.read', new=AsyncMock(side_effect=lambda *a: copy.deepcopy(record))):
                    if timeout:
                        with self.assertRaises(TimeoutError):
                            await ensure_addons(alt, ap, store, addons)
                        with self.assertRaises(AltegioError):
                            await ensure_addons(alt, ap, store, addons)
                    else:
                        after = await ensure_addons(alt, ap, store, addons)
                        self.assertEqual(len(after.services), 2)
                        await ensure_addons(alt, ap, store, addons)
                        self.assertEqual(db.execute('SELECT state FROM visit_service_additions').fetchone()[0], 'verified')
                self.assertEqual(len(posts), 1)
                line = posts[0]['records'][0]['attendance_service_items'][-1]
                self.assertEqual((line['id'], line['service_id'], line['cost_per_unit'], line['manual_cost']), (None, 12225983, 40000, 40000))
                db.close()

    async def test_existing_payments_block_the_addition(self):
        db = sqlite3.connect(':memory:')
        ap = NS(id=10, client_id=20, team_member_id=30, services=[dict(PROMO)])
        alt = NS(location_id=1, get_appointment=AsyncMock(return_value=ap), validate_actionable=AsyncMock(side_effect=lambda a: a),
                 _raw_record=AsyncMock(return_value={'documents': [{'id': 60, 'type_id': 7, 'record_id': 10, 'company_id': 1}]}),
                 _sale=AsyncMock(return_value={'state': {'payment_transactions': [1], 'loyalty_transactions': []}}),
                 _request=AsyncMock())
        with self.assertRaises(AltegioError):
            await ensure_addons(alt, ap, NS(db=db), [{'name': 'Бритье', 'price': 40000}])
        alt._request.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
