import unittest
from types import SimpleNamespace as NS

from auto_closing import report_price_correction


def appt(*services):
    return NS(services=[dict(id=i + 1, name=n, price=p) for i, (n, p) in enumerate(services)])


class ReportPriceTest(unittest.TestCase):
    def test_promo_takes_reported_price(self):
        a = appt(('Акция Все тело без ограничений за 650000 сум', 650000))
        self.assertEqual(report_price_correction(a, [dict(name='Акция Все тело без ограничений', price=600000)]), 600000)

    def test_addon_ignored(self):
        a = appt(('Акция Все тело', 650000))
        rep = [dict(name='Акция Все тело', price=600000), dict(name='Бритьё', price=50000)]
        self.assertEqual(report_price_correction(a, rep), 600000)

    def test_same_price_or_other_service_untouched(self):
        self.assertIsNone(report_price_correction(appt(('Акция', 200000)), [dict(name='Акция', price=200000)]))
        self.assertIsNone(report_price_correction(appt(('Зона L', 300000)), [dict(name='Комплекс 1', price=250000)]))
        self.assertIsNone(report_price_correction(appt(('Зона L', 300000), ('Зона S', 1)), [dict(name='Зона L', price=250000)]))
        self.assertIsNone(report_price_correction(appt(('Зона L', 300000)), []))

    def test_same_name_regular_service(self):
        self.assertEqual(report_price_correction(appt(('Зона L', 300000)), [dict(name='зона l', price=250000)]), 250000)


if __name__ == '__main__':
    unittest.main()


class NextTimeInBracketsTest(unittest.TestCase):
    def test_time_in_brackets(self):
        from report_parser import explicit_next_visit
        v = explicit_next_visit([{'role': 'user', 'content': 'Дата след. визита: 13.01.26(16:00)'}])
        self.assertEqual((v['day'], v['month'], v['time']), (13, 1, '16:00'))
        v = explicit_next_visit([{'role': 'user', 'content': 'Дата след. визита: 13.01.26(время обговорит)'}])
        self.assertIsNone(v['time'])


class OverlapConfirmTest(unittest.IsolatedAsyncioTestCase):
    async def test_409_is_confirmed_once(self):
        from altegio import AltegioError
        from visit_goods import save_attendance
        calls = []

        class Alt:
            location_id = 1

            async def _request(self, method, path, **kw):
                calls.append(kw['json']['ignore_conflicts'])
                if len(calls) == 1:
                    raise AltegioError('Altegio вернул ошибку 409. Повтор автоматически не выполняется.')
                return {'ok': True}
        self.assertEqual(await save_attendance(Alt(), {}, 'attendance_service_items'), {'ok': True})
        self.assertEqual(calls, [False, True])

    async def test_other_errors_not_retried(self):
        from altegio import AltegioError
        from visit_goods import save_attendance

        class Alt:
            location_id = 1
            n = 0

            async def _request(self, method, path, **kw):
                Alt.n += 1
                raise AltegioError('Altegio вернул ошибку 422. Повтор автоматически не выполняется.')
        with self.assertRaises(AltegioError):
            await save_attendance(Alt(), {}, 'attendance_service_items')
        self.assertEqual(Alt.n, 1)


class NextTimeAfterDotTest(unittest.TestCase):
    def test_dot_before_time(self):
        from report_parser import explicit_next_visit
        v = explicit_next_visit([{'role': 'user', 'content': 'Следующий визит: 29.12.  17:30'}])
        self.assertEqual((v['day'], v['month'], v['time']), (29, 12, '17:30'))


class DayRangeWithMonthWordTest(unittest.TestCase):
    def test_range_is_not_a_date(self):
        from report_parser import explicit_next_visit
        self.assertIsNone(explicit_next_visit([{'role': 'user', 'content': 'Дата след. визита: 5-6 января на мои смены.'}]))
