"""Регрессии бизнес-правил: python -m unittest discover -v."""
import copy
import unittest
from datetime import date, datetime

from rules import QUESTION_LANGUAGE_FALLBACK, build_plan, next_datetime

TODAY = date(2026, 11, 2)

DURDONA = {"client": "Дурдона", "time": "16:00", "report_date": None,
           "main_services": [{"name": "Отбеливание", "price": 686000}], "promo": False,
           "deposit_used": 300000, "payments": [{"method": "transfer", "amount": 386000}],
           "membership_visit": False, "pledge": 888000, "next_service": "ЛЭ Комплекс 1",
           "next_visit": {"day": 14, "month": 11, "time": "15:00"}, "total": 1274000, "questions": []}

OYGUL = {"client": "Ойгуль", "time": "12:00", "report_date": None,
         "main_services": [{"name": "Акция", "price": 550000}], "promo": True,
         "deposit_used": 0, "payments": [{"method": "cash", "amount": 550000}],
         "membership_visit": False, "pledge": 200000, "next_service": "ЛЭ Комплекс 1",
         "next_visit": {"day": 26, "month": 11, "time": "14:00"}, "total": 750000, "questions": [],
         # Pledge 200 000 is below 1/3 of this future membership: the promo-prepayment (pledge) scenario.
         # From 1/3 the membership is opened at once (owner 15.12.2026), see the 1/3 tests below.
         "membership_price": 2662000}

SYMBAT = {"client": "Сымбат", "time": "9:00", "report_date": None, "main_services": [],
          "promo": False, "deposit_used": 0, "payments": [], "membership_visit": True,
          "pledge": 0, "next_service": None,
          "next_visit": {"day": 31, "month": 1, "time": "09:00"}, "total": None, "questions": []}


class RuleTests(unittest.TestCase):
    def plan(self, report, **changes):
        return build_plan(dict(copy.deepcopy(report), **changes), TODAY)

    def blocked(self, report, **changes):
        plan = self.plan(report, **changes)
        self.assertTrue(plan.questions)
        self.assertEqual(plan.steps, [])

    def test_three_reports(self):
        for report in (DURDONA, OYGUL, SYMBAT):
            with self.subTest(client=report["client"]):
                self.assertFalse(self.plan(report).questions)

    def test_durdona_allocations(self):
        # Owner 2026-12-09: a regular service with a new pledge is closed like a promo one, inside the visit card.
        plan = self.plan(DURDONA)
        steps = plan.steps
        self.assertEqual([s.kind for s in steps], ["add_visit_topup_certificates", "pay_visit_deposit", "pay_visit_account", "mark_attended", "create_next"])
        self.assertEqual(steps[1].args["amount"], 300000)
        self.assertEqual(steps[2].args, {"amount": 386000 + 888000, "method": "transfer"})
        self.assertEqual(plan.membership_advance["amount"], 888000)
        self.assertEqual(plan.membership_advance["service_payment"], 386000)
        self.assertEqual(steps[-1].args["comment_template"], "пред 888000")
        self.assertEqual(steps[-1].args["service"], "ЛЭ Комплекс 1")

    def test_promo_allocations(self):
        # Promo + prepayment from 200 000: promo zeroed, its price moved to «+ предоплата», pledge -> certificate.
        plan = self.plan(OYGUL)
        self.assertFalse(plan.questions, plan.questions)
        self.assertEqual(plan.membership_advance["promo_price"], 550000)
        self.assertEqual(plan.membership_advance["service_payment"], 550000)
        self.assertEqual(plan.membership_advance["amount"], 200000)
        self.assertEqual([s.kind for s in plan.steps], ["add_visit_topup_certificates", "pay_visit_account", "mark_attended", "create_next"])
        self.assertEqual(plan.steps[1].args, {"method": "cash", "amount": 750000})

    def test_promo_with_large_prepayment_below_membership_third_still_zeroes_promo(self):
        # Дилфуза: promo 371 000, pledge 299 000, membership 3 088 800 (1/3 = 1 029 600).
        plan = self.plan(OYGUL, main_services=[{"name": "Акция", "price": 371000}], payments=[{"method": "cash", "amount": 670000}],
                         pledge=299000, total=670000, membership_price=3088800)
        self.assertFalse(plan.questions, plan.questions)
        self.assertEqual(plan.membership_advance["promo_price"], 371000)

    def test_promo_with_third_of_membership_opens_it_instead_of_pledge(self):
        # Owner 15.12.2026: from 1/3 the membership is opened at once, also after a promo; never a pledge.
        plan = self.plan(OYGUL, main_services=[{"name": "Акция", "price": 371000}], payments=[{"method": "cash", "amount": 1400600}],
                         pledge=1029600, total=1400600, membership_price=3088800)
        self.assertFalse(plan.questions, plan.questions)
        spec = plan.membership_advance
        self.assertEqual(spec["promo_price"], 371000)
        self.assertEqual(spec["purchase"]["payments"], [{"method": "cash", "amount": 1029600}])
        self.assertTrue(spec["purchase"]["no_session"])
        self.assertEqual([s.kind for s in plan.steps],
                         ["pay_visit_account", "add_visit_membership", "pay_visit_account", "mark_attended", "create_next"])
        self.assertEqual(plan.steps[0].args, {"method": "cash", "amount": 371000})

    def test_promo_just_below_third_is_still_a_pledge(self):
        plan = self.plan(OYGUL, main_services=[{"name": "Акция", "price": 371000}], payments=[{"method": "cash", "amount": 1400599}],
                         pledge=1029599, total=1400599, membership_price=3088800)
        self.assertFalse(plan.questions, plan.questions)
        self.assertEqual(plan.membership_advance["amount"], 1029599)

    def test_membership_next_year(self):
        steps = self.plan(SYMBAT).steps
        self.assertEqual([s.kind for s in steps], ["pay_membership", "mark_attended", "create_next"])
        self.assertEqual(steps[-1].args["dt"], datetime(2027, 1, 31, 9))
        self.assertEqual(steps[-1].args["comment_template"], "ост {balance}")
        self.assertEqual(steps[-1].args["status"], "waiting")

    def test_existing_membership_third_session_does_not_become_new_purchase(self):
        plan = self.plan(SYMBAT,membership_type_name='Комплекс 1',membership_total_visits=5,
                         membership_session=3,membership_price=2662000,membership_purchase=False)
        self.assertFalse(plan.questions)
        self.assertIsNone(plan.membership_purchase)
        self.assertEqual([s.kind for s in plan.steps],['pay_membership','mark_attended','create_next'])

    def test_low_pledge_keeps_paid_service_and_issues_advance_without_zeroing_price(self):
        plan=self.plan(OYGUL,pledge=100000,total=650000)
        self.assertFalse(plan.questions,plan.questions)
        self.assertEqual(plan.membership_advance['service_payment'],550000)
        self.assertEqual(plan.membership_advance['amount'],100000)
        self.assertEqual([s.kind for s in plan.steps],['add_visit_topup_certificates','pay_visit_account','mark_attended','create_next'])

    def test_low_pledge_with_prior_deposit_writes_deposit_off_first(self):
        # Шахло: promo 200 000, admin prepayment 50 000, cash 150 000 + pledge 50 000.
        plan=self.plan(OYGUL,main_services=[{"name":"Акция","price":200000}],deposit_used=50000,
                       payments=[{"method":"cash","amount":200000}],pledge=50000,total=200000)
        self.assertFalse(plan.questions,plan.questions)
        self.assertEqual(plan.membership_advance['service_payment'],150000)
        self.assertEqual(plan.membership_advance['deposit'],50000)
        self.assertEqual(plan.membership_advance['amount'],50000)
        self.assertEqual([s.kind for s in plan.steps],['add_visit_topup_certificates','pay_visit_deposit','pay_visit_account','mark_attended','create_next'])
        self.assertEqual(plan.steps[1].args['amount'],50000)

    def test_promo_without_pledge_is_regular_service_payment(self):
        plan = self.plan(OYGUL, pledge=0, total=550000, next_service=None)
        self.assertFalse(plan.questions)
        self.assertEqual([s.kind for s in plan.steps], ['pay_account', 'mark_attended', 'create_next'])
        self.assertEqual(plan.steps[0].args['amount'], 550000)

    def test_promo_without_pledge_still_checks_payment_total(self):
        self.blocked(OYGUL, pledge=0, total=650000, next_service=None)

    def test_guest_closing_does_not_require_next_visit_date(self):
        report = dict(OYGUL, pledge=0, total=550000, next_visit=None, next_service=None)
        plan = build_plan(report, TODAY, skip_next=True)
        self.assertFalse(plan.questions)
        self.assertEqual([s.kind for s in plan.steps], ['pay_account', 'mark_attended'])
        self.assertFalse(build_plan(report, TODAY).questions)

    def test_inconsistent_total_including_zero(self):
        for value in (0, 1, 1274001):
            with self.subTest(value=value):
                self.blocked(DURDONA, total=value)

    def test_missing_total(self):
        self.blocked(DURDONA, total=None)

    def test_inconsistent_services(self):
        self.blocked(DURDONA, deposit_used=300001)

    def test_questions_block_everything(self):
        self.blocked(DURDONA, questions=["Какой клиент?"])

    def test_no_next_visit(self):
        plan=self.plan(DURDONA,next_visit=None)
        self.assertFalse(plan.questions,plan.questions)
        self.assertEqual(plan.skip_next_reason,'no_next_date')
        self.assertNotIn('create_next',[s.kind for s in plan.steps])

    def test_next_date_without_time_uses_visit_time_not_slot_search(self):
        for next_visit in ({"day": 27, "month": 12, "time": None}, {"day": 27, "month": 12}):
            plan = self.plan(SYMBAT, next_visit=next_visit)
            self.assertFalse(plan.questions)
            self.assertNotIn("auto_time", plan.steps[-1].args)
            self.assertEqual(plan.steps[-1].args["dt"], datetime(2026, 12, 27, 9))

    def test_next_date_without_time_takes_current_visit_time(self):
        # Owner 14.12.2026: no time in the report -> same time as today's visit.
        plan = self.plan(SYMBAT, time="15:30", next_visit={"day": 27, "month": 12})
        self.assertFalse(plan.questions)
        self.assertNotIn("auto_time", plan.steps[-1].args)
        self.assertEqual(plan.steps[-1].args["dt"], datetime(2026, 12, 27, 15, 30))

    def test_date_only_today_is_not_rejected_for_placeholder_morning_time(self):
        plan = self.plan(SYMBAT, time="15:00", next_visit={"day": 2, "month": 11})
        self.assertFalse(plan.questions)
        self.assertTrue(plan.steps[-1].args["auto_time"])

    def test_bad_calendar_dates(self):
        for month, day in ((2, 30), (4, 31), (13, 1), (1, 0)):
            with self.subTest(month=month, day=day):
                self.blocked(SYMBAT, next_visit={"day": day, "month": month, "time": "09:00"})

    def test_leap_year(self):
        dt = next_datetime({"day": 29, "month": 2, "time": "9:00"}, TODAY)
        self.assertEqual(dt, datetime(2028, 2, 29, 9))

    def test_explicit_year_preserved(self):
        plan = self.plan(SYMBAT, next_visit={"day": 31, "month": 1, "year": 2029, "time": "09:00"})
        self.assertEqual(plan.steps[-1].args["dt"].year, 2029)

    def test_explicit_past_year(self):
        self.blocked(SYMBAT, next_visit={"day": 31, "month": 1, "year": 2025, "time": "09:00"})

    def test_next_before_current(self):
        self.blocked(SYMBAT, next_visit={"day": 2, "month": 11, "time": "08:00"})

    def test_bad_report_date(self):
        self.blocked(SYMBAT, report_date={"day": 31, "month": 4})

    def test_report_date_at_new_year(self):
        plan = build_plan(dict(SYMBAT, report_date={"day": 31, "month": 12}), date(2027, 1, 1))
        self.assertEqual(plan.visit_date, date(2026, 12, 31))

    def test_bad_schema(self):
        for changes in ({"deposit_used": -1}, {"pledge": True}, {"total": "1274000"}, {"time": "25:00"}, {"promo": "false"}, {"unknown_rule": 1}, {"payments": [{"method": "card", "amount": 386000}]}):
            with self.subTest(changes=changes):
                self.blocked(DURDONA, **changes)

    def test_missing_required_fields(self):
        self.assertTrue(build_plan({"client": "А"}, TODAY).questions)

    def test_non_object(self):
        self.assertTrue(build_plan([], TODAY).questions)

    def test_mixed_membership_and_money(self):
        self.blocked(SYMBAT, deposit_used=1)

    def test_multiple_promo_services(self):
        self.blocked(OYGUL, main_services=[{"name": "Акция", "price": 500000}, {"name": "Доп", "price": 50000}])

    def test_pledge_with_two_payment_methods_needs_allocation(self):
        payments = [{"method": "cash", "amount": 300000}, {"method": "transfer", "amount": 86000}]
        self.blocked(DURDONA, payments=payments)
        self.assertFalse(self.plan(DURDONA, payments=payments, pledge_method="transfer").questions)

    def test_pledge_without_money_for_services(self):
        self.blocked(DURDONA, deposit_used=686000, payments=[], total=888000)
        self.assertFalse(self.plan(DURDONA, deposit_used=686000, payments=[], total=888000, pledge_method="cash").questions)

    def test_pledge_requires_next_service(self):
        self.blocked(DURDONA, next_service=None)

    def test_partial_report_does_not_invent_client_or_time(self):
        plan = self.plan(SYMBAT, client=None, time=None, membership_visit=False,
                         payments=[{"method": "transfer", "amount": 2224000}], total=2224000,
                         next_visit={"day": 7, "month": 12, "time": "10:00"})
        self.assertEqual(plan.client, "")
        self.assertEqual(plan.time, "")
        self.assertIn("Укажите имя клиента.", plan.questions)
        self.assertTrue(any("время текущего визита" in q for q in plan.questions))
        self.assertEqual(plan.steps, [])

    def test_foreign_questions_never_reach_user_or_allow_execution(self):
        questions = [
            "客户姓名和本次就诊时间是什么？",
            "本次服务及价格是什么？ «Посещ: 1/6»?",
            "What does 2500000 mean?",
        ]
        plan = self.plan(DURDONA, questions=questions)
        self.assertEqual(plan.questions, [QUESTION_LANGUAGE_FALLBACK])
        self.assertEqual(plan.steps, [])

    def test_russian_questions_preserve_the_specific_clarification(self):
        questions = ["Что означает сумма 2500000?", "«Посещ: 1/6» — списание абонемента?"]
        plan = self.plan(DURDONA, questions=questions)
        self.assertEqual(plan.questions, questions)
        self.assertEqual(plan.steps, [])

    def test_pledge_remainder_is_not_lost(self):
        plan = self.plan(DURDONA, pledge=888500, total=1274500)
        self.assertEqual(plan.steps[-1].args["comment_template"], "пред 888500")


if __name__ == "__main__":
    unittest.main()
