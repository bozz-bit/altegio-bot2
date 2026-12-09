import copy
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from datetime import timedelta
from pathlib import Path

from altegio import Altegio, Appointment, Prepared
from executor import execute
from rules import Step, build_plan
from storage import Store
from test_rules import DURDONA, OYGUL, SYMBAT, TODAY
# Deposit + transfer without a new pledge: still the legacy card-less closing path.
PLAIN = dict(DURDONA, pledge=0, total=386000)


class FakeAltegio(Altegio):
    def __init__(self, fail=None, waiting=False):
        self.location_id = 1309808
        self.calls = []
        self.fail = fail
        self.waiting = waiting
        self.comment = "Не менять"

    async def find_appointment(self, *args):
        if self.fail == "find":
            raise ValueError("Неоднозначный клиент")
        return Appointment(10, 20, "Клиент", "", 30, 40, "Услуга")

    async def prepare_execution(self, appt, plan):
        if self.fail == "preflight":
            raise ValueError("Нет остатка/кассы/первого визита/свободного окна")
        a = plan.steps[-1].args
        return Prepared(99 if self.waiting else appt.team_member_id, a["service"], a["dt"], self.waiting)

    async def validate_actionable(self, appt):
        return appt

    async def record(self, kind, *args):
        self.calls.append((kind, args))
        if self.fail == kind:
            raise TimeoutError("Ответ потерян после изменения")

    async def pay_with_deposit(self, *args):
        await self.record("deposit", *args)

    async def pay_with_account(self, *args):
        await self.record("account", *args)

    async def create_certificate(self, *args):
        await self.record("certificate", *args)

    async def set_promo_prices(self, *args):
        await self.record("promo", *args)

    async def pay_with_membership(self, *args):
        await self.record("membership", *args)
        return "2/7"

    async def mark_attended(self, *args):
        await self.record("attended", *args)

    async def create_appointment(self, *args):
        await self.record("next", *args)


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "bot.sqlite3")
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    async def test_automatic_pause_guard_runs_after_preflight_before_first_write(self):
        alt=FakeAltegio()
        await execute(build_plan(SYMBAT,TODAY),alt,self.store,before_write=lambda:False)
        self.assertEqual(alt.calls,[])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM executions').fetchone()[0],0)

    async def test_membership_comment_and_attendance(self):
        alt = FakeAltegio()
        result = await execute(build_plan(SYMBAT, TODAY), alt, self.store)
        self.assertNotIn("❌", result)
        self.assertEqual([x[0] for x in alt.calls], ["membership", "attended", "next"])
        self.assertEqual(alt.calls[-1][1][-2:], ("ост 2/7", "waiting"))
        self.assertEqual(alt.calls[-1][1][1], 30)
        self.assertEqual(alt.comment, "Не менять")

    async def test_waiting_list(self):
        alt = FakeAltegio(waiting=True)
        plan = build_plan(PLAIN, TODAY)
        before = copy.deepcopy(plan)
        await execute(plan, alt, self.store)
        self.assertEqual(alt.calls[-1][1][1], 99)
        self.assertEqual(alt.calls[-1][1][-2:], ("", "waiting"))
        self.assertEqual(plan, before)

    async def test_promo(self):
        # Promo with a prepayment is closed through the visit card (service advance), never the legacy set_promo path.
        plan = build_plan(OYGUL, TODAY)
        self.assertNotIn("set_promo", [s.kind for s in plan.steps])
        self.assertEqual(plan.membership_advance["promo_price"], 550000)

    async def test_questions_block_api(self):
        alt = FakeAltegio()
        plan = build_plan(dict(DURDONA, total=1), TODAY)
        await execute(plan, alt, self.store)
        self.assertEqual(alt.calls, [])

    async def test_preflight_before_any_write(self):
        for failure in ("find", "preflight"):
            alt = FakeAltegio(fail=failure)
            result = await execute(build_plan(DURDONA, TODAY), alt, self.store)
            self.assertIn("Ничего не изменено", result)
            self.assertEqual(alt.calls, [])

    async def test_unknown_step_blocks_api(self):
        alt = FakeAltegio()
        plan = build_plan(SYMBAT, TODAY)
        plan.steps.insert(0, Step("unknown", "Неизвестно"))
        await execute(plan, alt, self.store)
        self.assertEqual(alt.calls, [])

    async def test_no_retry_after_timeout_or_restart(self):
        alt = FakeAltegio(fail="account")
        plan = build_plan(PLAIN, TODAY)
        result = await execute(plan, alt, self.store)
        self.assertIn("может быть неизвестен", result)
        self.assertEqual([x[0] for x in alt.calls], ["deposit", "account"])
        self.store.close()
        self.store = Store(self.path)
        alt = FakeAltegio()
        result = await execute(plan, alt, self.store)
        self.assertIn("Автоматический повтор запрещён", result)
        self.assertEqual(alt.calls, [])
        events = self.store.db.execute("SELECT kind,state FROM events").fetchall()
        self.assertEqual(events[-1], ("pay_account", "started"))

    async def test_no_repeat_on_success(self):
        alt = FakeAltegio()
        plan = build_plan(SYMBAT, TODAY)
        await execute(plan, alt, self.store)
        await execute(plan, alt, self.store)
        self.assertEqual(len(alt.calls), 3)

    async def test_stub_cannot_mutate(self):
        alt = Altegio()
        appt = Appointment(10, 20, "Клиент", "", 30, 40, "Услуга")
        with patch.object(alt, "find_appointment", new=AsyncMock(return_value=appt)), patch.object(alt, "validate_actionable", new=AsyncMock(return_value=appt)), patch.object(alt, "_request", new=AsyncMock(side_effect=AssertionError("Настоящий API запрещён в тесте"))):
            result = await execute(build_plan(SYMBAT, TODAY), alt, self.store)
        self.assertIn("Ничего не изменено", result)

    async def test_changed_status_or_master_blocks_all_writes(self):
        alt = FakeAltegio()
        with patch.object(alt, "validate_actionable", new=AsyncMock(side_effect=ValueError("Запись вне фильтра"))), patch.object(alt, "prepare_execution", new=AsyncMock()) as prepare:
            result = await execute(build_plan(SYMBAT, TODAY), alt, self.store)
        self.assertIn("Ничего не изменено", result)
        prepare.assert_not_awaited()
        self.assertEqual(alt.calls, [])

    async def test_owner_and_chat_and_one_use(self):
        key = self.store.put(1, 2, "Отчёт", build_plan(SYMBAT, TODAY), TODAY)
        self.assertIsNone(self.store.claim(key, 3, 2, "ok", TODAY))
        self.assertIsNone(self.store.claim(key, 1, 3, "no", TODAY))
        plan = self.store.claim(key, 1, 2, "ok", TODAY)
        self.assertEqual(plan, build_plan(SYMBAT, TODAY))
        self.assertIsNone(self.store.claim(key, 1, 2, "ok", TODAY))

    async def test_expiry_and_day_rollover(self):
        plan = build_plan(SYMBAT, TODAY)
        key = self.store.put(1, 2, "Отчёт", plan, TODAY, ttl=-1)
        self.assertIsNone(self.store.claim(key, 1, 2, "ok", TODAY))
        key = self.store.put(1, 2, "Отчёт", plan, TODAY)
        self.assertIsNone(self.store.claim(key, 1, 2, "ok", TODAY + timedelta(days=1)))

    async def test_cancel_and_supersede(self):
        plan = build_plan(SYMBAT, TODAY)
        key = self.store.put(1, 2, "Отчёт", plan, TODAY)
        self.assertIsNotNone(self.store.claim(key, 1, 2, "no", TODAY))
        self.assertIsNone(self.store.claim(key, 1, 2, "ok", TODAY))
        key = self.store.put(1, 2, "Отчёт", plan, TODAY)
        self.store.invalidate(1, 2)
        self.assertIsNone(self.store.claim(key, 1, 2, "ok", TODAY))

    async def test_confirmation_survives_restart(self):
        key = self.store.put(1, 2, "Отчёт", build_plan(SYMBAT, TODAY), TODAY)
        self.store.close()
        self.store = Store(self.path)
        self.assertIsNotNone(self.store.claim(key, 1, 2, "ok", TODAY))
        with self.assertRaises(ValueError):
            self.store.put(1, 2, "Отчёт", build_plan(SYMBAT, TODAY), TODAY)


if __name__ == "__main__":
    unittest.main()
