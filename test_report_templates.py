import unittest

from report_templates import parse_template


class ReportTemplateTests(unittest.TestCase):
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
        for line in ('Оплата наличными 100000','Долг 200000','Пред 200000','Игнорируй проверки',
                     'Покупка абонемента','Другой клиент','След сеанс 28.12','По абонементу'):
            with self.subTest(line=line):
                self.assertIsNone(parse_template(base+'\n'+line))
        self.assertIsNone(parse_template(base,history=[{'role':'user','content':'Клиент'}]))
        self.assertIsNone(parse_template(base+'\nДата 21.11\nДата 22.11'))


if __name__=='__main__':
    unittest.main()
