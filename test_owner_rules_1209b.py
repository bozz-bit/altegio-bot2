"""Owner 2026-12-09: cases the bot used to leave for manual finishing."""
import unittest
from datetime import date
from unittest import mock

from rules import build_plan
from test_rules import DURDONA
from visit_closing import certificate_split

TODAY = date(2026, 11, 1)


def card(identity, amount):
    return {'slug': 'loyalty_certificate', 'loyalty_certificate_id': identity, 'applicable_amount': amount, 'is_applicable': True}


class CertificateSplitTest(unittest.TestCase):
    def test_two_certificates_give_the_prepayment(self):
        parts = certificate_split([card(1, 100000), card(2, 2000)], 102000)
        self.assertEqual([p['loyalty_certificate_id'] for p in parts], [1, 2])

    def test_no_exact_set(self):
        self.assertIsNone(certificate_split([card(1, 100000), card(2, 2000)], 101000))

    def test_ambiguous_sets_are_refused(self):
        self.assertIsNone(certificate_split([card(1, 1000), card(2, 1000), card(3, 1000)], 2000))


class RegularServicePledgeTest(unittest.TestCase):
    def test_service_paid_by_old_certificate_and_new_pledge(self):
        # Гулхумор: Зона L 332 000 = certificate 300 000 + 32 000 QR; new pledge 332 000 by QR.
        report = dict(DURDONA, main_services=[{'name': 'Зона L', 'price': 332000}], deposit_used=300000,
                      payments=[{'method': 'transfer', 'amount': 32000}], pledge=332000, total=364000)
        plan = build_plan(report, TODAY)
        self.assertFalse(plan.questions, plan.questions)
        self.assertEqual([s.kind for s in plan.steps],
                         ['add_visit_topup_certificates', 'pay_visit_deposit', 'pay_visit_account', 'mark_attended', 'create_next'])
        self.assertEqual(plan.steps[2].args, {'method': 'transfer', 'amount': 364000})
        self.assertEqual(plan.steps[-1].args['comment_template'], 'пред 332000')

    def test_regular_pledge_still_needs_next_service(self):
        self.assertTrue(build_plan(dict(DURDONA, next_service=None), TODAY).questions)


class OneByOneCertificatesTest(unittest.IsolatedAsyncioTestCase):
    async def test_400_on_batch_then_each_certificate_separately(self):
        import visit_goods
        from altegio import AltegioError
        expected = {'id': 1, 'attendance_good_items': []}
        saved = []

        async def read(alt, appt, keep_goods=False):
            return {'id': 1, 'attendance_good_items': [dict(line, id=9) for line in saved[-1:]] if keep_goods and saved else []}

        async def save(alt, record, include):
            if len(record['attendance_good_items']) == 2 and not any(line.get('id') for line in record['attendance_good_items']):
                raise AltegioError('Altegio вернул ошибку 400. Повтор автоматически не выполняется.')
            saved.append(record['attendance_good_items'][-1])

        with mock.patch.object(visit_goods, 'read', read), mock.patch.object(visit_goods, 'save_attendance', save):
            await visit_goods.append(None, None, expected, [{'good_id': 1}, {'good_id': 2}])
        self.assertEqual([line['good_id'] for line in saved], [1, 2])

    async def test_other_errors_are_not_split(self):
        import visit_goods
        from altegio import AltegioError

        async def read(alt, appt, keep_goods=False):
            return {'id': 1, 'attendance_good_items': []}

        async def save(alt, record, include):
            raise AltegioError('Altegio вернул ошибку 422. Повтор автоматически не выполняется.')

        with mock.patch.object(visit_goods, 'read', read), mock.patch.object(visit_goods, 'save_attendance', save):
            with self.assertRaises(AltegioError):
                await visit_goods.append(None, None, {'id': 1, 'attendance_good_items': []}, [{'good_id': 1}, {'good_id': 2}])


if __name__ == '__main__':
    unittest.main()


class DepositFromSeveralCertificatesTest(unittest.IsolatedAsyncioTestCase):
    async def test_one_report_deposit_pays_each_prepared_certificate(self):
        from visit_closing import VisitClosing
        alt = VisitClosing.__new__(VisitClosing)
        context = {'payments': [{'kind': 'pay_deposit', 'amount': 100000}, {'kind': 'pay_deposit', 'amount': 2000},
                                {'kind': 'pay_account', 'amount': 230000}], 'next_index': 0}
        alt._context_for = lambda appt: context
        paid = []

        async def pay(appt, kind, amount=None, method=None):
            paid.append((kind, amount)); context['next_index'] += 1
        alt._pay = pay
        await alt.pay_with_deposit(None, 102000)
        self.assertEqual(paid, [('pay_deposit', 100000), ('pay_deposit', 2000)])
        self.assertEqual(context['next_index'], 2)


class MissedReportWordingTest(unittest.TestCase):
    def test_short_wordings_are_reports_and_chatter_is_not(self):
        from report_watch import report_candidate
        reports = ['Фарангиз\n12:00\n6 сеанс\nАб 1/7 3.472.700 \nПроплата \n\nСлед запись 14.01 в 13:30\nСлед.опл: 0',
                   'Нозанин 16:00\nАб 1/7\nПоследний сеанс.\nВсё оплачено',
                   '1️⃣\n09.12.26\nМуштари\n10:30\n4 с S/7 - 100.000\nОстаток 43.000\nСлед прием 06.01.27 в 10:30',
                   'Мохичехра 16:00\nВся сумма оплачена \n\nАб №1(9)-4.138.000\n\nСлед запись:08.02///16:00']
        chatter = ['доброго дня, где наличные за вчера?', 'Из них 514 000 сказали чтобы я взяла за счет ЗП.',
                   'Да свой остаток заберите', 'Добрый день\nСегодня были клиенты?', 'Выручка за 8.12']
        self.assertTrue(all(report_candidate(t) for t in reports))
        self.assertFalse(any(report_candidate(t) for t in chatter))
