"""Настоящий адаптер с искусственным Altegio: деньги и клиенты не меняются."""
import copy
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from altegio import Altegio, AltegioError
from executor import execute, prepare_plan
from rules import build_plan
from storage import Store
from test_altegio import LOCATION, raw_appointment
from test_rules import SYMBAT
from visit_closing import integer


class ClosingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name) / "journal.sqlite3"))
        self.alt = Altegio(LOCATION)
        self.raw = raw_appointment()
        self.raw.update(comment="Текущий комментарий не менять", documents=[{"id": 60, "type_id": 7, "company_id": LOCATION, "visit_id": 50, "record_id": 10}])
        self.member = {"id": 80, "is_united_balance": True, "is_united_balance_unlimited": False,
                       "united_balance": 3, "is_frozen": False, "number": "test-number",
                       "type": {"united_balance_services_count": 7, "is_code_required": True}}
        self.sale = {"state": {"items": [{"id": 70, "record_id": 10, "service_id": 40, "amount": 1, "cost_to_pay_total": 100000}],
                               "payment_transactions": [], "loyalty_transactions": [], "deposit_holds": []}, "payment_methods": []}
        self.remaining = 100000
        self.posts, self.created = [], None
        self.mode = None
        self.calendars = None
        self.purchase_debt = 0
        self.certificates = []
        self.patches = [patch.object(self.alt, "_request", new=self.request),
                        patch.object(self.alt, "working_masters", new=AsyncMock(return_value={30: "Мастер"})),
                        patch.object(self.alt, "team_members", new=AsyncMock(return_value={30: "Мастер", 31: "Другой мастер", 99: "Лист ожидания"})),
                        patch.object(self.alt, "list_appointments", new=AsyncMock(return_value=[])),
                        patch.object(self.alt, "validate_actionable", new=AsyncMock(side_effect=lambda a: a))]
        for mock in self.patches:
            mock.start()

    def tearDown(self):
        for mock in reversed(self.patches):
            mock.stop()
        self.store.close()
        self.temp.cleanup()

    def plan(self, kind="cash", **overrides):
        membership = kind == "membership"
        report = dict(SYMBAT, client="Тестовая Клиентка", time="09:00", report_date={"day": 2, "month": 1, "year": 2020},
                      next_visit={"day": 2, "month": 1, "year": 2030, "time": "09:00"}, membership_visit=membership,
                      main_services=[] if membership else [{"name": "ЛЭ Комплекс 1", "price": 100000}],
                      payments=[] if membership or kind == "deposit" else [{"method": kind, "amount": 100000}],
                      deposit_used=100000 if kind == "deposit" else 0, total=0 if kind in ("membership", "deposit") else 100000)
        report.update(overrides)
        plan = build_plan(report, date(2026, 11, 21), LOCATION)
        self.assertFalse(plan.questions)
        plan.appointment_id, plan.client_id = 10, 20
        return plan

    def payment_options(self):
        options = [{"slug": "account", "is_applicable": True, "applicable_amount": self.remaining,
                    "account_id": identity, "account": {"is_cash": cash, "title": title}, "is_partial_allowed": True}
                   for identity, cash, title in [(90, True, "Касса наличные"), (91, False, "Касса перевод")]]
        options += [{"slug": "loyalty_abonement", "is_applicable": self.remaining > 0, "applicable_amount": self.remaining,
                     "applicable_count": 1, "loyalty_abonement_id": 80, "loyalty_abonement": self.member},
                    {"slug": "deposit", "is_applicable": True, "applicable_amount": self.remaining, "deposit_id": 95}]
        if self.mode == "ambiguous_cash":
            options.append(dict(options[0], account_id=92))
        if self.mode == "ambiguous_membership":
            options.append(dict(options[2], loyalty_abonement_id=81))
        if self.mode == "two_visits":
            options[2]["applicable_count"] = 2
        return options

    async def request(self, method, path, **kwargs):
        if method == "GET":
            if path == f"/locations/{LOCATION}/client/20/loyalty":
                return {"data": {"abonements": [{"id": 80, "goods_transaction_id": 200}], "certificates": self.certificates}}
            if "/storage_operations/goods_transactions/" in path:
                return {"data": {"id": 200, "document_id": 210, "company_id": LOCATION, "client_id": 20}}
            if path.endswith("/sale/210"):
                return {"data": {"state": {"items": [{"id": 200, "good_id": 300, "cost_to_pay_total": 300000}],
                                           "payment_transactions": [{"id": 400, "sale_item_id": 200, "amount": 300000 - self.purchase_debt}], "loyalty_transactions": []},
                                 "payment_methods": [{"slug": "account", "is_applicable": True, "applicable_amount": self.purchase_debt}]}}
            if "/appointments/" in path and "/attendances/" not in path:
                return {"data": copy.deepcopy(self.created if path.endswith("/11") else self.raw)}
            if "/attendances/" in path:
                return {"data": [{"id": "10"}, {"id": "12"}] if self.mode == "linked" else [{"id": "10"}]}
            if "/sale/60" in path:
                self.sale["payment_methods"] = copy.deepcopy(self.payment_options())
                return {"data": copy.deepcopy(self.sale)}
            if "/services/40" in path and kwargs.get("api_version") == 2:
                return {"data": {"id": "40", "relationships": {"resources": {"data": []}}}}
            if path == f"/services/{LOCATION}/40":
                return {"data": {"id": 40, "active": 1, "is_multi": False, "price_min": 100000, "price_max": 100000,
                                 "staff": [{"id": key, "seance_length": 900} for key in (30, 31, 99)]}}
            if "/timetable/seances/" in path:
                if self.calendars is not None:
                    return {"data": [{"time": time, "is_free": free} for time, free in self.calendars.get(int(path.split("/")[-2]), {}).items()]}
                return {"data": [{"time": time, "is_free": self.mode != "busy"} for time in ("09:00", "09:05", "09:10")]}
            raise AssertionError("Неожиданное чтение: " + path)
        self.posts.append((path, copy.deepcopy(kwargs.get("json"))))
        if path.endswith("/payment"):
            payment = kwargs["json"]["payment"]
            method = payment["method"]
            if method["slug"] == "account":
                self.sale["state"]["payment_transactions"].append({"id": 100 + len(self.posts), "account_id": method["account_id"], "amount": payment["amount"]})
                self.remaining -= payment["amount"]
            elif method["slug"] == "deposit":
                self.sale["state"]["loyalty_transactions"].append({"id": 100 + len(self.posts), "type_id": 11, "deposit": {"id": 95}, "amount": payment["amount"]})
                self.remaining -= payment["amount"]
            else:
                self.assertEqual(payment["number"], "test-number")
                self.assertNotIn("amount", payment)
                self.member["united_balance"] -= 2 if self.mode == "wrong_membership_count" else 1
                self.sale["state"]["loyalty_transactions"].append({"id": 100 + len(self.posts), "type_id": 9,
                                                                  "loyalty_abonement_id": 80, "loyalty_abonement": copy.deepcopy(self.member), "amount": self.remaining,
                                                                  "document_id": 60, "operation_id": 700, "sale_item_id": 70, "sale_item_type": "service"})
                if self.mode in ("price_correction", "wrong_correction_member", "wrong_correction_item", "double_membership_use"):
                    primary = self.sale["state"]["loyalty_transactions"][-1]
                    primary["amount"] -= 12000
                    correction = dict(primary, id=primary["id"] + 1, type_id=10, amount=12000)
                    if self.mode == "wrong_correction_member":
                        correction["loyalty_abonement_id"] = 81
                    if self.mode == "wrong_correction_item":
                        correction["sale_item_id"] = 71
                    if self.mode == "double_membership_use":
                        correction["type_id"] = 9
                    self.sale["state"]["loyalty_transactions"].append(correction)
                self.remaining = 0
            self.raw["attendance"] = 1
            if self.mode == 'guest_card_created':
                self.raw['client']['id'] = 200
                self.raw['visit_id'] = 300
                self.raw['documents'][0]['visit_id'] = 300
            if self.mode == "timeout_after_payment":
                raise TimeoutError()
            return {"data": copy.deepcopy(self.sale)}
        if path.endswith("/attendance"):
            self.assertEqual(kwargs["json"], {"attendance": 1})
            self.raw["attendance"] = 1
            return {"data": {"attendance": 1}}
        if path.endswith("/appointments"):
            if self.mode == "booking_failure":
                raise AltegioError("Время занято")
            body = kwargs["json"]
            self.created = copy.deepcopy(self.raw)
            self.created.update(id=11, staff_id=body["staff_id"], datetime=body["datetime"], attendance=0, comment=body["comment"], seance_length=body["seance_length"])
            if self.mode == "dict_booking":
                return {"data": {"id": 11}}
            if self.mode == "unknown_booking_response":
                return {"data": {"unexpected": True}}
            return {"data": [{"id": 11}]}
        raise AssertionError("Неожиданное изменение: " + path)

    async def prepared(self, kind="cash", **overrides):
        plan = self.plan(kind, **overrides)
        await prepare_plan(plan, self.alt)
        self.assertFalse(self.posts)
        return plan

    async def assert_closes(self, kind):
        result = await execute(await self.prepared(kind), self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.remaining, 0)
        self.assertEqual(self.raw["attendance"], 1)
        self.assertEqual(self.raw["comment"], "Текущий комментарий не менять")
        self.assertEqual(self.created["attendance"], 0)
        body = self.posts[-1][1]
        self.assertFalse(body["save_if_busy"])
        self.assertEqual(body["client"], {"id": 20})
        references = self.store.db.execute("SELECT body FROM execution_results").fetchall()
        self.assertTrue(any("next_appointment_id" in row[0] for row in references))

    async def test_cash_closing(self):
        await self.assert_closes("cash")

    async def test_transfer_closing(self):
        await self.assert_closes("transfer")

    async def test_promo_without_pledge_closes_as_transfer_without_price_rewrite(self):
        result = await execute(await self.prepared('transfer', promo=True), self.alt, self.store)
        self.assertNotIn('❌', result)
        self.assertEqual(self.remaining, 0)
        self.assertEqual(self.raw['attendance'], 1)
        self.assertEqual(self.raw['comment'], 'Текущий комментарий не менять')
        self.assertEqual(self.created['attendance'], 0)

    def guest_plan(self, kind='transfer', **overrides):
        self.raw['client'] = {'name': 'Тестовая Клиентка'}
        self.raw['visit_id'] = 0
        self.raw['documents'][0]['visit_id'] = 0
        plan = self.plan(kind, **overrides)
        plan.client_id = 0
        return plan

    async def test_guest_payment_without_card_or_visit_id_warns_and_never_books(self):
        plan = self.guest_plan(promo=True)
        await prepare_plan(plan, self.alt)
        self.assertFalse(self.posts)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result)
        self.assertEqual(self.remaining, 0)
        self.assertEqual(self.raw['attendance'], 1)
        self.assertEqual(self.raw['comment'], 'Текущий комментарий не менять')
        self.assertIn('Номер телефона не указан', result)
        self.assertIn('Следующая запись не создавалась', result)
        self.assertIsNone(self.created)
        self.assertFalse(any(path.endswith('/appointments') for path, _ in self.posts))

    async def test_guest_contacts_are_frozen_but_not_saved_in_quote(self):
        plan = self.guest_plan()
        self.raw['client'].update(phone='+10000000001', email='guest@example.test')
        await prepare_plan(plan, self.alt)
        quote = json.dumps(plan.execution_quote)
        self.assertNotIn('+10000000001', quote)
        self.assertNotIn('guest@example.test', quote)
        self.raw['client']['phone'] = '+10000000002'
        result = await execute(plan, self.alt, self.store)
        self.assertIn('Ничего не изменено', result)
        self.assertFalse(self.posts)

    async def test_guest_with_phone_does_not_get_a_false_missing_phone_warning(self):
        plan = self.guest_plan()
        contact = {'name': 'Тестовая Клиентка', 'phone': '+10000000001', 'email': 'guest@example.test'}
        self.raw['client'] = dict(contact)
        await prepare_plan(plan, self.alt)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result)
        self.assertNotIn('Номер телефона не указан', result)
        self.assertIn('Следующая запись не создавалась', result)
        self.assertIsNone(self.created)

    async def test_server_assigning_card_during_payment_does_not_break_closing(self):
        plan = self.guest_plan()
        self.mode = 'guest_card_created'
        await prepare_plan(plan, self.alt)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result)
        self.assertEqual(self.raw['client']['id'], 200)
        self.assertIsNone(self.created)

    async def test_guest_uncertain_payment_never_repeats(self):
        plan = self.guest_plan()
        self.mode = 'timeout_after_payment'
        await prepare_plan(plan, self.alt)
        result = await execute(plan, self.alt, self.store)
        self.assertIn('❌', result)
        count = len(self.posts)
        await execute(plan, self.alt, self.store)
        self.assertEqual(len(self.posts), count)
        self.assertEqual(len([p for p, _ in self.posts if p.endswith('/payment')]), 1)

    async def test_guest_never_reads_future_schedule_or_service_metadata(self):
        plan = self.guest_plan()
        with patch.object(self.alt, 'list_appointments', new=AsyncMock(side_effect=AssertionError('Не нужен календарь'))), patch.object(self.alt, '_booking_services', new=AsyncMock(side_effect=AssertionError('Не нужны услуги следующего визита'))):
            await prepare_plan(plan, self.alt)
            result = await execute(plan, self.alt, self.store)
        self.assertNotIn('❌', result)
        self.assertIsNone(self.created)

    async def test_guest_loyalty_operations_still_need_a_real_customer(self):
        for kind in ('membership', 'deposit'):
            with self.subTest(kind=kind):
                plan = self.guest_plan(kind)
                with self.assertRaisesRegex(AltegioError, 'Без карточки'):
                    await prepare_plan(plan, self.alt)
                self.assertFalse(self.posts)

    async def test_deposit_closing(self):
        await self.assert_closes("deposit")

    async def test_membership_consumes_exactly_one_and_uses_verified_balance_comment(self):
        result = await execute(await self.prepared("membership"), self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.member["united_balance"], 2)
        self.assertEqual(self.created["comment"], "ост 2/7")
        self.assertEqual(len([path for path, _ in self.posts if path.endswith("/payment")]), 1)

    async def test_ambiguous_accounts_memberships_and_multiple_writeoffs_stop_before_money(self):
        for mode, kind in [("ambiguous_cash", "cash"), ("ambiguous_membership", "membership"), ("two_visits", "membership"), ("linked", "cash")]:
            self.mode = mode
            with self.subTest(mode=mode), self.assertRaises(AltegioError):
                await prepare_plan(self.plan(kind), self.alt)
            self.assertFalse(self.posts)

    async def test_stale_confirmed_quote_blocks_changed_balance(self):
        plan = await self.prepared("membership")
        self.member["united_balance"] = 2
        result = await execute(plan, self.alt, self.store)
        self.assertIn("изменились", result)
        self.assertFalse(self.posts)

    async def test_legacy_confirmation_without_quote_cannot_write(self):
        result = await execute(self.plan(), self.alt, self.store)
        self.assertIn("Пришлите отчёт заново", result)
        self.assertFalse(self.posts)

    async def test_timeout_after_money_is_never_retried(self):
        plan = await self.prepared()
        self.mode = "timeout_after_payment"
        self.assertIn("может быть неизвестен", await execute(plan, self.alt, self.store))
        await execute(plan, self.alt, self.store)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.store.db.execute("SELECT state FROM executions").fetchone()[0], "needs_review")

    async def test_wrong_membership_deduction_stops_before_next_record(self):
        plan = await self.prepared("membership")
        self.mode = "wrong_membership_count"
        self.assertIn("❌", await execute(plan, self.alt, self.store))
        self.assertEqual(len(self.posts), 1)
        self.assertIsNone(self.created)

    async def test_booking_failure_after_payment_does_not_repeat_charge(self):
        plan = await self.prepared()
        self.mode = "booking_failure"
        self.assertIn("❌", await execute(plan, self.alt, self.store))
        await execute(plan, self.alt, self.store)
        self.assertEqual(len([path for path, _ in self.posts if path.endswith("/payment")]), 1)

    async def test_quote_contains_no_current_comment_or_membership_number(self):
        plan = await self.prepared("membership")
        serialized = json.dumps(plan.execution_quote, ensure_ascii=False)
        self.assertNotIn("test-number", serialized)
        self.assertNotIn(self.raw["comment"], serialized)

    async def test_incorrect_service_price_stops_before_money(self):
        plan = self.plan()
        plan.reported_services[0]["price"] += 1
        with self.assertRaises(AltegioError):
            await prepare_plan(plan, self.alt)
        self.assertFalse(self.posts)

    async def test_fractional_money_is_never_rounded(self):
        for value in ("1.5", True, float("nan"), -1):
            with self.assertRaises(AltegioError):
                integer(value)

    async def test_combined_deposit_and_cash_checks_each_payment_and_total(self):
        plan = self.plan("deposit")
        plan.steps[0].args["amount"] = 30000
        from rules import Step
        plan.steps.insert(1, Step("pay_account", "Наличные", {"method": "cash", "amount": 70000}))
        await prepare_plan(plan, self.alt)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual([body["payment"]["amount"] for path, body in self.posts if path.endswith("/payment")], [30000, 70000])

    async def test_changed_membership_between_preflight_and_payment_stops_before_post(self):
        plan = await self.prepared("membership")
        # prepare_execution проходит, затем баланс меняется при самом последнем чтении.
        original = self.alt._unchanged
        async def changed():
            self.member["united_balance"] -= 1
            return await original()
        with patch.object(self.alt, "_unchanged", new=changed):
            result = await execute(plan, self.alt, self.store)
        self.assertIn("❌", result)
        self.assertFalse(self.posts)

    async def test_missing_number_allowed_when_code_not_required(self):
        self.member.update(number="")
        self.member["type"]["is_code_required"] = False
        plan = await self.prepared("membership")
        # Проверяем подготовку без кода; тестовый сервер требует номер для своего базового сценария.
        self.assertNotIn("number", self.alt._closing["payments"][0])
        self.assertIsNotNone(plan.execution_quote)

    async def test_holds_and_existing_payments_block_preflight(self):
        self.sale["state"]["deposit_holds"] = [{"id": 77, "status": "active"}]
        with self.assertRaises(AltegioError):
            await prepare_plan(self.plan(), self.alt)
        self.assertFalse(self.posts)

    async def test_busy_scheduled_master_is_booked_over_slot_not_waiting_list(self):
        # Owner 11.12: never «Лист ожидания» while a master is on the schedule.
        self.mode = "busy"
        plan = await self.prepared()
        self.assertFalse(plan.execution_quote["next"]["waiting"])
        self.assertTrue(plan.execution_quote["next"]["overbook"])
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertNotEqual(self.posts[-1][1]["staff_id"], 99)
        self.assertTrue(self.posts[-1][1]["save_if_busy"])
        self.assertEqual(self.created["attendance"], 0)

    async def test_replayed_success_never_charges_twice(self):
        plan = await self.prepared()
        await execute(plan, self.alt, self.store)
        await execute(plan, self.alt, self.store)
        self.assertEqual(len([path for path, _ in self.posts if path.endswith("/payment")]), 1)

    async def test_public_operations_cannot_target_another_appointment(self):
        plan = await self.prepared()
        wrong = replace(self.alt._closing["appointment"], id=999)
        for operation in (lambda: self.alt.pay_with_account(wrong, "cash", 100000),
                          lambda: self.alt.mark_attended(wrong),
                          lambda: self.alt.create_appointment(wrong, 30, None, plan.steps[-1].args["dt"], "")):
            with self.assertRaises(AltegioError):
                await operation()
        self.assertFalse(self.posts)

    async def test_membership_price_recalculation_is_not_a_second_visit(self):
        plan = await self.prepared("membership")
        self.assertNotIn("{balance}", plan.steps[-1].text)
        self.assertIn("2/7", plan.steps[-1].text)
        self.mode = "price_correction"
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.member["united_balance"], 2)
        self.assertEqual(self.created["comment"], "ост 2/7")
        references = self.store.db.execute("SELECT body FROM execution_results WHERE step=1").fetchone()[0]
        self.assertEqual(len(json.loads(references)["transaction_ids"]), 2)

    async def test_wrong_price_correction_or_double_use_never_passes_verification(self):
        for mode in ("wrong_correction_member", "wrong_correction_item", "double_membership_use"):
            # Проверяем валидатор отдельно: чужие строки нельзя принять как пересчёт.
            from visit_closing import verify_membership_redemption
            payment = {"method": {"loyalty_abonement_id": 80}, "amount": 100000, "before": 3, "total": 7}
            member = dict(self.member, united_balance=2)
            transactions = [{"id": 101, "type_id": 9, "loyalty_abonement_id": 80, "loyalty_abonement": member,
                             "amount": 88000, "document_id": 60, "operation_id": 700, "sale_item_id": 70, "sale_item_type": "service"}]
            correction = dict(transactions[0], id=102, type_id=10, amount=12000)
            correction[{"wrong_correction_member": "loyalty_abonement_id", "wrong_correction_item": "sale_item_id", "double_membership_use": "type_id"}[mode]] = {"wrong_correction_member": 81, "wrong_correction_item": 71, "double_membership_use": 9}[mode]
            self.remaining = 0
            self.sale["payment_methods"] = self.payment_options()
            with self.subTest(mode=mode), self.assertRaises(AltegioError):
                verify_membership_redemption(payment, self.sale, [*transactions, correction], 60)

    async def failed_membership_with_confirmed_plan(self):
        plan = await self.prepared("membership")
        day = date(2026, 11, 21)
        key = self.store.put(1, 2, "confirmed test report", plan, day)
        self.store.claim(key, 1, 2, "ok", day)
        self.store.begin_execution(LOCATION, 10)
        self.store.event(LOCATION, 10, 1, "pay_membership", "started")
        self.mode = "price_correction"
        await self.alt.pay_with_membership(self.alt._closing["appointment"])
        self.store.finish(LOCATION, 10, "needs_review")
        return key

    async def test_recovery_verifies_payment_and_only_creates_approved_next_booking(self):
        from recovery import recover_membership_booking
        key = await self.failed_membership_with_confirmed_plan()
        dry = await recover_membership_booking(self.store, self.alt, key, 1, 2)
        self.assertEqual(dry["comment"], "ост 2/7")
        self.assertEqual(len(self.posts), 1)
        result = await recover_membership_booking(self.store, self.alt, key, 1, 2, apply=True)
        self.assertEqual(result["next_appointment_id"], 11)
        self.assertEqual(self.member["united_balance"], 2)
        self.assertEqual(len([path for path, _ in self.posts if path.endswith("/payment")]), 1)
        self.assertEqual(self.store.db.execute("SELECT state FROM executions").fetchone()[0], "done")
        with self.assertRaises(AltegioError):
            await recover_membership_booking(self.store, self.alt, key, 1, 2, apply=True)

    async def test_recovery_requires_original_owner_confirmation(self):
        from recovery import recover_membership_booking
        key = await self.failed_membership_with_confirmed_plan()
        with self.assertRaises(AltegioError):
            await recover_membership_booking(self.store, self.alt, key, 999, 2, apply=True)
        self.assertEqual(len(self.posts), 1)

    async def test_recovery_does_not_move_occupied_confirmed_time(self):
        from recovery import recover_membership_booking
        key = await self.failed_membership_with_confirmed_plan()
        self.mode = "busy"
        with self.assertRaises(AltegioError):
            await recover_membership_booking(self.store, self.alt, key, 1, 2, apply=True)
        self.assertEqual(len(self.posts), 1)

    async def test_booking_object_response_is_verified_without_a_retry(self):
        plan = await self.prepared()
        self.mode = "dict_booking"
        self.assertNotIn("❌", await execute(plan, self.alt, self.store))
        self.assertEqual(self.created["id"], 11)

    async def test_reconcile_created_booking_uses_only_reads(self):
        from recovery import recover_membership_booking, reconcile_existing_booking
        key = await self.failed_membership_with_confirmed_plan()
        self.mode = "unknown_booking_response"
        with self.assertRaises(AltegioError):
            await recover_membership_booking(self.store, self.alt, key, 1, 2, apply=True)
        self.alt.list_appointments.return_value = [self.alt._appointment(self.created)]
        count = len(self.posts)
        result = await reconcile_existing_booking(self.store, self.alt, key, 1, 2)
        self.assertEqual(result["next_appointment_id"], 11)
        self.assertEqual(len(self.posts), count)
        self.assertEqual(self.store.db.execute("SELECT state FROM executions").fetchone()[0], "done")

    async def test_matching_debt_written_after_balance_without_paying_it_again(self):
        self.purchase_debt = 100000
        plan = await self.prepared("membership", debt=100000)
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.created["comment"], "ост 2/7 долг 100000")
        self.assertEqual(self.purchase_debt, 100000)
        self.assertEqual(len([path for path, _ in self.posts if path.endswith("/payment")]), 1)

    async def test_small_debt_and_certificate_are_preserved_without_comments_or_spending(self):
        self.purchase_debt=9999
        self.certificates=[{'id':500,'balance':9999,'expiration_date':None}]
        plan=await self.prepared('membership',debt=0,prepayment_left=9999)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.created['comment'],'ост 2/7')
        self.assertEqual(self.purchase_debt,9999)
        self.assertEqual(self.certificates[0]['balance'],9999)

    async def test_exact_threshold_debt_still_appears(self):
        self.purchase_debt=10000
        plan=await self.prepared('membership',debt=0)
        self.assertEqual(plan.steps[-1].args['comment_template'],'ост {balance} долг 10000')

    async def test_small_separate_certificate_does_not_inflate_reported_prepayment(self):
        self.certificates=[{'id':500,'balance':200000,'expiration_date':None},
                           {'id':501,'balance':9999,'expiration_date':None}]
        plan=await self.prepared(prepayment_left=200000)
        finance=plan.execution_quote['financial_context']
        self.assertEqual(finance['prepayment'],209999)
        self.assertEqual(finance['display_prepayment'],200000)
        result=await execute(plan,self.alt,self.store)
        self.assertNotIn('❌',result,result)
        self.assertEqual(self.created['comment'],'пред 200000')
        self.assertEqual(sum(c['balance'] for c in self.certificates),209999)

    async def test_missing_or_rounded_report_debt_uses_exact_selected_debt(self):
        self.purchase_debt = 100000
        for debt in (None, 0, 200000):
            with self.subTest(debt=debt):
                plan=await self.prepared("membership", debt=debt)
                self.assertEqual(plan.steps[-1].args['comment_template'],'ост {balance} долг 100000')
                self.assertEqual(plan.execution_quote['financial_context']['debt'],100000)
        self.assertFalse(self.posts)

    async def test_explicit_zero_debt_also_checks_the_only_membership(self):
        self.purchase_debt = 100000
        plan=await self.prepared("cash", debt=0)
        self.assertEqual(plan.execution_quote['financial_context']['debt'],100000)
        self.assertFalse(self.posts)

    async def test_certificate_prepayment_is_verified_and_not_charged_again(self):
        self.certificates = [{"id": 500, "balance": 200000, "expiration_date": None}]
        plan = await self.prepared(prepayment_left=200000)
        day = date(2026, 11, 21)
        key = self.store.put(1, 2, "test", plan, day)
        restored = self.store.claim(key, 1, 2, "ok", day)
        self.assertNotIn("❌", await execute(restored, self.alt, self.store))
        self.assertEqual(self.created["comment"], "пред 200000")
        self.assertEqual(self.certificates[0]["balance"], 200000)

    async def test_certificate_mismatch_prevents_writes(self):
        self.certificates = [{"id": 500, "balance": 100000}]
        with self.assertRaises(AltegioError):
            await self.prepared(prepayment_left=200000)
        self.assertFalse(self.posts)

    async def test_date_only_finds_first_full_window_and_freezes_it_for_confirmation(self):
        plan = self.plan("membership")
        plan.steps[-1].args["auto_time"] = True
        # В 09:00 есть только 5 минут. Полное 15-минутное окно начинается в 09:10.
        self.calendars = {30: {"08:00": True, "09:00": True, "09:05": False,
                               "09:10": True, "09:15": True, "09:20": True}}
        with patch.object(self.alt, "_request", new=AsyncMock(wraps=self.request)) as reads:
            await prepare_plan(plan, self.alt)
        self.assertEqual(plan.steps[-1].args["dt"].strftime("%H:%M"), "09:10")
        self.assertIn("09:10", plan.steps[-1].text)
        self.assertEqual(sum("/timetable/seances/" in c.args[1] for c in reads.await_args_list), 1)
        # После подтверждения появилось более раннее окно. Подтверждённое время не сдвигаем.
        self.calendars[30]["09:05"] = True
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.created["datetime"], "2030-01-02T09:10:00")

    async def test_auto_time_uses_earliest_master_and_original_master_breaks_ties(self):
        plan = self.plan()
        plan.steps[-1].args["auto_time"] = True
        self.alt.working_masters.return_value = {30: "Мастер", 31: "Другой мастер"}
        self.calendars = {30: {"10:00": True, "10:05": True, "10:10": True},
                          31: {"09:00": True, "09:05": True, "09:10": True}}
        await prepare_plan(plan, self.alt)
        self.assertEqual(plan.execution_quote["next"]["staff"], 31)
        self.assertEqual(plan.steps[-1].args["dt"].strftime("%H:%M"), "09:00")
        self.calendars[30] = dict(self.calendars[31])
        await prepare_plan(plan, self.alt)
        self.assertEqual(plan.execution_quote["next"]["staff"], 30)

    async def test_auto_time_without_working_masters_uses_waiting_at_nine(self):
        self.alt.working_masters.return_value = {}
        plan = self.plan()
        plan.steps[-1].args["auto_time"] = True
        await prepare_plan(plan, self.alt)
        self.assertTrue(plan.execution_quote["next"]["waiting"])
        self.assertEqual(plan.steps[-1].args["dt"].strftime("%H:%M"), "09:00")

    async def test_auto_time_today_skips_past_slots(self):
        self.alt._next_services = [{"id": 40, "staff": {30: 900}}]
        self.alt._technical_break = 0
        self.calendars = {30: {"09:00": True, "09:05": True, "09:10": True,
                               "12:00": True, "12:05": True, "12:10": True, "12:15": True}}
        chosen = await self.alt._first_available(self.alt._appointment(self.raw), None,
                                                date(2030, 1, 2), datetime(2030, 1, 2, 12, 2))
        self.assertEqual(chosen.dt.strftime("%H:%M"), "12:05")

    async def test_explicit_time_is_not_changed_by_auto_rule(self):
        plan = self.plan()
        await prepare_plan(plan, self.alt)
        self.assertNotIn("auto_time", plan.steps[-1].args)
        self.assertEqual(plan.steps[-1].args["dt"].strftime("%H:%M"), "09:00")


def test_finished_membership_comment_owner_1812():
    from closing_policy import finished_membership
    assert finished_membership('ост 0/7') == 'абонемент закончился'
    assert finished_membership('ост 0/7 долг 300000') == 'абонемент закончился долг 300000'
    assert finished_membership('ост 0/5+1') == 'абонемент закончился, подарок 1'
    assert finished_membership('ост 3/7 долг 5000') == 'ост 3/7 долг 5000'
    assert finished_membership('ост 10/10') == 'ост 10/10'
