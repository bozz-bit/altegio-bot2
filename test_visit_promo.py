import unittest

from visit_promo import PREPAYMENT_SERVICE, rewritten


class RewrittenTests(unittest.TestCase):
    def test_states(self):
        promo = 'Акция Подмышки + Бикини + Голени за 371000 сум'
        self.assertEqual(rewritten([{'name': promo, 'price': 371000}], 371000), 'todo')
        self.assertEqual(rewritten([{'name': promo, 'price': 0}, {'name': PREPAYMENT_SERVICE, 'price': 371000}], 371000), 'done')
        self.assertIsNone(rewritten([{'name': promo, 'price': 300000}], 371000))
        self.assertIsNone(rewritten([{'name': 'Зона L', 'price': 371000}], 371000))
        self.assertEqual(rewritten([{'name': promo, 'price': 371000}, {'name': 'Бритье', 'price': 50000}], 371000), 'todo')
        self.assertIsNone(rewritten([{'name': promo, 'price': 0}, {'name': PREPAYMENT_SERVICE, 'price': 100000}], 371000))


if __name__ == '__main__':
    unittest.main()
