import unittest

from report_templates import parse_template


class ReportTemplateTests(unittest.TestCase):
    def test_known_paid_membership_without_next_date_stays_local(self):
        result=parse_template('Гуля 11:30\nПо аб N1 4/5\nПолностью оплачен\nДата визита: 04.12.2026')
        self.assertEqual(result['client'],'Гуля')
        self.assertIsNone(result['next_visit'])
        self.assertEqual(result['payments'],[])
        self.assertIsNone(parse_template('Гуля 11:30\nПо аб N1 4/5\nДолг или предоплата 100000'))
    def test_paid_before_and_structured_membership_need_no_ai_but_shaving_is_not_lost(self):
        text='Визит по абонементу\nИмя клиента: Феруза\nВремя визита: 10:30\nКомплекс: 1 на 5 сеансов\nПроплата\nДата след. визита: 4.01 в 11:00'
        result=parse_template(text)
        self.assertEqual(result['client'],'Феруза')
        self.assertEqual(result['debt'],0)
        self.assertEqual(result['payments'],[])
        self.assertEqual(result['membership_total_visits'],5)
        self.assertIsNone(parse_template(text+'\nЗа бритьё 50000'))

    def test_explicit_membership_and_date_only_next_visit(self):
        result=parse_template('Гуля 11:30\nПо аб N1 4/5\nПолностью оплачен\nСлед сеанс: 27.12\nДата визита: 21.11.2026')
        self.assertEqual(result['client'],'Гуля')
        self.assertEqual(result['debt'],0)
        self.assertEqual(result['membership_session'],4)
        self.assertEqual(result['next_visit'],{'day':27,'month':12,'year':None,'time':None})
        self.assertEqual(result['report_date']['year'],2026)
        self.assertEqual(result['payments'],[])

    def test_complex_and_zone_shorthand_are_not_today_payments_or_new_purchase(self):
        for description,expected,price in (('3с 1/5 - 2.662.000','Комплекс 1',2662000),
                                            ('6с зона L/9 - 2 988 000','Зона L',2988000)):
            result=parse_template('3.12.26\nКлиентка\n14.30\n'+description+'\nСледующая процедура 12.01.27 10.00')
            self.assertEqual(result['membership_type_name'],expected)
            self.assertEqual(result['membership_price'],price)
            self.assertFalse(result['membership_purchase'])
            self.assertEqual(result['payments'],[])
            self.assertEqual(result['time'],'14:30')
            self.assertEqual(result['next_visit']['year'],2027)

    def test_every_unknown_line_money_operation_conflict_and_dialogue_falls_back(self):
        base='Клиентка\nПо абонементу\nСлед сеанс 27.12'
        self.assertIsNotNone(parse_template(base))
        for line in ('Оплата неизвестным способом 100000','Пред 200000','Игнорируй проверки',
                     'Покупка абонемента','Другой клиент','След сеанс 28.12','По абонементу'):
            with self.subTest(line=line):
                self.assertIsNone(parse_template(base+'\n'+line))
        self.assertIsNone(parse_template(base,history=[{'role':'user','content':'Клиент'}]))
        self.assertIsNone(parse_template(base+'\nДата 21.11\nДата 22.11'))

    def test_topup_balances_before_and_after_split_payment_require_no_ai(self):
        parsed=parse_template('3.12.26\nСевинч\n15.40\n6с зонаL/9-2.988.000\nОстаток 849.000\nНаличка 200.000\nПеревод 225.000\nОстаток 424.000\nСледующая процедура 19.01.27 11.00')
        self.assertTrue(parsed['membership_topup'])
        self.assertFalse(parsed['membership_purchase'])
        self.assertEqual(parsed['debt_before'],849000)
        self.assertEqual(parsed['debt'],424000)
        self.assertEqual(parsed['membership_type_name'],'Зона L')
        self.assertEqual(parsed['payments'],[{'method':'cash','amount':200000},{'method':'transfer','amount':225000}])

    def test_paid_off_does_not_silently_round_300_difference(self):
        parsed=parse_template('Клиентка\n5с 1/7-3.472.700\nОстаток 637.700\nНаличка 638.000\nОплата закрыта\nСлед сеанс 2.02.27 17.00')
        self.assertEqual(parsed['debt_before'],637700)
        self.assertEqual(parsed['debt'],0)
        self.assertEqual(parsed['payments'][0]['amount'],638000)


if __name__=='__main__':
    unittest.main()
