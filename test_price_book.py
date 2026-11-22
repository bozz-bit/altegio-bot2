import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from price_book import (COMPLEX_PRICES, COMPLEX_SESSION_PRICES, ZONE_PRICES,
                        membership_price, identity, approved, display_lines)
from membership_purchase import catalog, matches_type


def kind(**updates):
    value = {'id': 1, 'title': 'Комплекс 5 х5 3960000', 'cost': 3960000, 'salon_group_id': 1142942,
             'united_balance_services_count': 5, 'is_united_balance': True, 'is_united_balance_unlimited': False,
             'is_archived': False}
    value.update(updates)
    return value


class PhotoPriceTests(unittest.TestCase):
    def test_all_twenty_four_photo_totals_match_per_session_prices(self):
        self.assertEqual(set(COMPLEX_PRICES), {1, 2, 3, 4, 5, 6})
        for number, prices in COMPLEX_PRICES.items():
            self.assertEqual(set(prices), {3, 5, 7, 9})
            for visits, total in prices.items():
                self.assertEqual(total, COMPLEX_SESSION_PRICES[number][visits] * visits)
        self.assertEqual(COMPLEX_PRICES[1][3], 1706100)
        self.assertEqual(COMPLEX_PRICES[5][5], 3960000)
        self.assertEqual(COMPLEX_PRICES[6][9], 7421400)

    def test_zones_use_multiplication_for_any_positive_session_count(self):
        self.assertEqual(ZONE_PRICES, {'S': 99000, 'M': 307000, 'L': 332000, 'XL': 411000})
        self.assertEqual(membership_price('zone', 'S', 3), 297000)
        self.assertEqual(membership_price('zone', 'M', 5), 1535000)
        self.assertEqual(membership_price('zone', 'L', 6), 1992000)
        self.assertEqual(membership_price('zone', 'XL', 9), 3699000)
        self.assertIsNone(membership_price('zone', 'S', 0))
        self.assertIsNone(membership_price('zone', 'S', True))

    def test_unapproved_prices_and_unrelated_products_are_excluded(self):
        self.assertTrue(approved(kind()))
        for fields in ({'cost': 4233600}, {'title': 'Комплекс 5 -15% х5', 'cost': 3366000},
                       {'title': 'Массаж 30 х5'}, {'title': 'Отбеливание комплекс 5 х5'},
                       {'title': 'Комплекс 5 х5 муж'}, {'is_united_balance_unlimited': True},
                       {'cost': '3960000.1'}, {'united_balance_services_count': 7}):
            with self.subTest(fields=fields):
                self.assertFalse(approved(kind(**fields)))

    def test_other_currencies_are_not_filtered_by_uzbek_price_book(self):
        self.assertTrue(approved(kind(salon_group_id=999, title='Другая услуга', cost=100)))

    def test_zone_aliases_and_api_balance_count(self):
        for title, code in [('Зона Сх7 693000', 'S'), ('Зона м х5', 'M'), ('Л×3', 'L'), ('Зона ХЛ x9', 'XL')]:
            self.assertEqual(identity(title), ('zone', code))
        self.assertTrue(approved(kind(title='Зона л 2324000 х7', cost=2324000, united_balance_services_count=7)))
        self.assertTrue(matches_type(kind(title='Зона Сх7', cost=693000, united_balance_services_count=7), 'Зона S', 7))
        self.assertFalse(matches_type(kind(title='Зона Сх7', cost=693000, united_balance_services_count=7), 'Зона M', 7))

    def test_display_merges_only_identical_labels_not_source_types(self):
        rows = [kind(), kind(id=2)]
        self.assertEqual(display_lines(rows), ['• Комплекс 5 ×5 — 3 960 000'])
        self.assertEqual(len(rows), 2)


class CatalogFilterTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_filters_new_sales_but_audit_can_read_all_types(self):
        rows = [kind(), kind(id=2, cost=4233600), kind(id=3, title='Отбеливание комплекс 5 х5')]
        alt = SimpleNamespace(location_id=1304220, _request=AsyncMock(return_value={'data': rows}))
        self.assertEqual(await catalog(alt), [rows[0]])
        self.assertEqual(await catalog(alt, include_unapproved=True), rows)
        self.assertEqual(rows[1]['cost'], 4233600)
