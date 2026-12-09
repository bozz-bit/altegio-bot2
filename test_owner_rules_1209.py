import unittest
from visit_closing import promo_next_title
from parser_instructions import SYSTEM


class PromoNextTitleTests(unittest.TestCase):
    def test_whole_body(self):
        self.assertEqual(promo_next_title('Акция Все тело без ограничений за 650000 сум'), 'Комплекс 6')
        self.assertEqual(promo_next_title('акция все тело'), 'Комплекс 6')

    def test_bikini_underarms(self):
        self.assertEqual(promo_next_title('Акция Подмышки + Бикини за 250000 сум'), 'Комплекс 1')
        self.assertEqual(promo_next_title('Акция Подмышки + Бикини + Голени за 371000 сум'), 'Комплекс 2')
        self.assertEqual(promo_next_title('Акция Бикини полностью за 200000сум'), 'Зона L')
        self.assertIsNone(promo_next_title('Акция Подмышки + Бикини + Ноги полностью за 428000 сум'))

    def test_unknown_promo(self):
        self.assertIsNone(promo_next_title('Акция Одна зона за 171000 сум'))


class InstructionTests(unittest.TestCase):
    def test_owner_rules_present(self):
        self.assertIn('«Предоплата X» — новый pledge сегодня', SYSTEM)
        self.assertIn('total=Итого/Общ=pay+pledge, без депозита/сертификата', SYSTEM)


if __name__ == '__main__':
    unittest.main()
