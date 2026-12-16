"""Фильтр рабочих колонок и приоритет следующего мастера, без реального API."""
import unittest
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from altegio import Altegio, AltegioError
from test_altegio import DAY, LOCATION, appointment


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_unnamed_inactive_staff_does_not_hide_named_working_columns(self):
        alt=Altegio(LOCATION)
        members={'data':[{'id':'30','attributes':{'name':'Мастер'}},{'id':'31','attributes':{'name':''}}]}
        rows=[{'staff_id':30,'date':DAY.isoformat(),'slots':[{'from':'09:00','to':'18:00'}]},
              {'staff_id':31,'date':DAY.isoformat(),'slots':[]}]
        async def request(method,path,**kw):return {'data':rows} if path.endswith('/schedule') else members
        with patch.object(alt,'_request',new=request):
            self.assertEqual(await alt.working_masters(DAY),{30:'Мастер'})
            rows[1]['slots']=[{'from':'09:00','to':'18:00'}]
            with self.assertRaises(AltegioError):await alt.working_masters(DAY)

    async def test_schedule_excludes_waiting_list_and_days_off(self):
        alt = Altegio(LOCATION)
        rows = [{"staff_id": key, "date": DAY.isoformat(), "slots": slots} for key, slots in
                [(30, [{"from": "09:00", "to": "22:00"}]),
                 (31, []), (99, [{"from": "09:00", "to": "21:00"}])]]
        with patch.object(alt, "team_members", new=AsyncMock(return_value={30: "Анастасия", 31: "Другой мастер", 99: "Лист ожидания"})), patch.object(alt, "_request", new=AsyncMock(return_value={"data": rows})) as request:
            self.assertEqual(await alt.working_masters(DAY), {30: "Анастасия"})
        self.assertEqual(request.await_args.kwargs["params"], {"start_date": (DAY-timedelta(days=1)).isoformat(), "end_date": DAY.isoformat()})

    async def test_unknown_or_malformed_schedule_is_not_no_masters(self):
        alt = Altegio(LOCATION)
        for rows in (None, [{"staff_id": 999, "date": DAY.isoformat(), "slots": []}],
                     [{"staff_id": 30, "date": "2020-01-06", "slots": []}],
                     [{"staff_id": 30, "date": DAY.isoformat(), "slots": None}],
                     [{"staff_id": 30, "date": DAY.isoformat(), "slots": [{}]}]):
            with self.subTest(rows=rows), patch.object(alt, "team_members", new=AsyncMock(return_value={30: "Мастер"})), patch.object(alt, "_request", new=AsyncMock(return_value={"data": rows})):
                with self.assertRaises(AltegioError):
                    await alt.working_masters(DAY)

    async def test_adjacent_days_returned_by_api_do_not_change_selected_working_columns(self):
        alt=Altegio(LOCATION)
        rows=[{'staff_id':30,'date':DAY.isoformat(),'slots':[{'from':'09:00','to':'18:00'}]},
              {'staff_id':31,'date':(DAY+timedelta(days=1)).isoformat(),'slots':[{'from':'09:00','to':'18:00'}]}]
        with patch.object(alt,'team_members',new=AsyncMock(return_value={30:'Сегодня',31:'Завтра'})),patch.object(alt,'_request',new=AsyncMock(return_value={'data':rows})):
            self.assertEqual(await alt.working_masters(DAY),{30:'Сегодня'})

    async def test_one_several_or_no_working_masters_only_confirmed(self):
        alt = Altegio(LOCATION)
        rows = [replace(appointment(), id=i, team_member_id=master, attendance=status)
                for i, (master, status) in enumerate([(30, 2), (31, 2), (99, 2), (30, 0), (30, 1), (30, -1), (30, None)], 1)]
        for masters, expected in [({30: "Анастасия"}, [1]), ({30: "Анастасия", 31: "Мастер"}, [1, 2]), ({}, [1, 2, 3])]:
            with self.subTest(masters=masters), patch.object(alt, "working_masters", new=AsyncMock(return_value=masters)), patch.object(alt, "list_appointments", new=AsyncMock(return_value=rows)):
                self.assertEqual([a.id for a in await alt.list_confirmed_appointments(DAY)], expected)

    async def test_schedule_error_does_not_broaden_list(self):
        alt = Altegio(LOCATION)
        with patch.object(alt, "working_masters", new=AsyncMock(side_effect=AltegioError("Недоступно"))), patch.object(alt, "list_appointments", new=AsyncMock()) as read:
            with self.assertRaises(AltegioError):
                await alt.list_confirmed_appointments(DAY)
            # Чтение записей может начаться параллельно, но результат не выдаётся.
            read.assert_awaited_once()

    async def test_day_reads_start_together_instead_of_waiting_for_each_other(self):
        alt = Altegio(LOCATION)
        started = {name: asyncio.Event() for name in ("members", "schedule", "appointments")}

        async def read(name, result):
            started[name].set()
            await asyncio.gather(*(event.wait() for event in started.values()))
            return result

        async def members():
            return await read("members", {30: "Анастасия"})

        async def schedule(*args, **kwargs):
            return await read("schedule", {"data": [{"staff_id": 30, "date": DAY.isoformat(), "slots": [{"from": "09:00", "to": "22:00"}]}]})

        async def appointments(day):
            return await read("appointments", [appointment()])

        with patch.object(alt, "team_members", new=members), patch.object(alt, "_request", new=schedule), patch.object(alt, "list_appointments", new=appointments):
            result = await asyncio.wait_for(alt.list_confirmed_appointments(DAY), timeout=2)
        self.assertEqual([row.id for row in result], [appointment().id])

    async def test_stale_status_and_waiting_column_cannot_be_processed(self):
        alt, expected = Altegio(LOCATION), appointment()
        for current in [replace(expected, attendance=status) for status in (0, 1, -1, None)] + [replace(expected, deleted=True)]:
            with self.subTest(current=current), patch.object(alt, "get_appointment", new=AsyncMock(return_value=current)):
                with self.assertRaises(AltegioError):
                    await alt.validate_actionable(expected)
        with patch.object(alt, "get_appointment", new=AsyncMock(return_value=expected)), patch.object(alt, "working_masters", new=AsyncMock(return_value={31: "Другой мастер"})):
            with self.assertRaises(AltegioError):
                await alt.validate_actionable(expected)

    async def test_directory_reads_v2_and_only_names(self):
        alt = Altegio(LOCATION)
        with patch.object(alt, "_request", new=AsyncMock(return_value={"data": [{"id": "30", "attributes": {"name": "Анастасия"}}]})) as request:
            self.assertEqual(await alt.team_members(), {30: "Анастасия"})
            self.assertEqual(request.await_args.kwargs["api_version"], 2)
            self.assertNotIn("include", request.await_args.kwargs["params"])


class NextMasterTests(unittest.IsolatedAsyncioTestCase):
    async def choose(self, masters, availability, members=None):
        alt = Altegio(LOCATION)
        with patch.object(alt, "working_masters", new=AsyncMock(return_value=masters)), patch.object(alt, "is_master_free", new=AsyncMock(side_effect=availability)) as check, patch.object(alt, "team_members", new=AsyncMock(return_value=members if members is not None else {99: "Лист ожидания"})):
            result = await alt.choose_next_master(appointment(), "ЛЭ Комплекс 1", datetime(2027, 1, 2, 9))
        return result, [c.args[0] for c in check.await_args_list]

    async def test_same_master_has_priority(self):
        result, checks = await self.choose({20: "Другой", 30: "Анастасия"}, [True])
        self.assertEqual(result.team_member_id, 30)
        self.assertEqual(checks, [30])
        self.assertFalse(result.uses_waiting_list)

    async def test_other_free_master_when_same_busy_or_off(self):
        for masters, availability, expected_checks in [({20: "Другой", 30: "Анастасия"}, [False, True], [30, 20]), ({20: "Другой"}, [True], [20])]:
            result, checks = await self.choose(masters, availability)
            self.assertEqual(result.team_member_id, 20)
            self.assertEqual(checks, expected_checks)

    async def test_no_masters_goes_to_branch_waiting_list(self):
        result, _ = await self.choose({}, [])
        self.assertEqual(result.team_member_id, 99)
        self.assertTrue(result.uses_waiting_list)

    async def test_all_busy_books_scheduled_master_over_busy_slot(self):
        # Owner 11.12: never «Лист ожидания» while a master is on the schedule.
        result, _ = await self.choose({20: "Другой", 30: "Анастасия"}, [False, False])
        self.assertEqual(result.team_member_id, 30)
        self.assertFalse(result.uses_waiting_list)
        self.assertTrue(result.overbook)

    async def test_unknown_availability_and_ambiguous_waiting_list_stop(self):
        for availability in [[AltegioError("Недоступно")], [None]]:
            with self.assertRaises(AltegioError):
                await self.choose({30: "Анастасия"}, availability)
        for members in ({}, {98: "Лист ожидания", 99: "Лист ожидания"}):
            with self.assertRaises(AltegioError):
                await self.choose({}, [], members)
