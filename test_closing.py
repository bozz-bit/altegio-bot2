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

    def plan(self, kind="cash"):
        membership = kind == "membership"
        report = dict(SYMBAT, client="Тестовая Клиентка", time="09:00", report_date={"day": 2, "month": 1, "year": 2020},
                      next_visit={"day": 2, "month": 1, "year": 2030, "time": "09:00"}, membership_visit=membership,
                      main_services=[] if membership else [{"name": "ЛЭ Комплекс 1", "price": 100000}],
                      payments=[] if membership or kind == "deposit" else [{"method": kind, "amount": 100000}],
                      deposit_used=100000 if kind == "deposit" else 0, total=0 if kind in ("membership", "deposit") else 100000)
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
                                                                  "loyalty_abonement_id": 80, "loyalty_abonement": copy.deepcopy(self.member), "amount": self.remaining})
                self.remaining = 0
            self.raw["attendance"] = 1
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
            return {"data": [{"id": 11}]}
        raise AssertionError("Неожиданное изменение: " + path)

    async def prepared(self, kind="cash"):
        plan = self.plan(kind)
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

    async def test_deposit_closing(self):
        await self.assert_closes("deposit")

    async def test_membership_consumes_exactly_one_and_uses_verified_balance_comment(self):
        result = await execute(await self.prepared("membership"), self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.member["united_balance"], 2)
        self.assertEqual(self.created["comment"], "2/7")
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

    async def test_waiting_list_is_explicit_and_preserves_zero_status(self):
        self.mode = "busy"
        plan = await self.prepared()
        self.assertTrue(plan.execution_quote["next"]["waiting"])
        result = await execute(plan, self.alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual(self.posts[-1][1]["staff_id"], 99)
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
