import asyncio
import sqlite3
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import night_close
from night_close import due_days, ensure_tables, heart_closed, mark_location, mentioned


def db_with_cases(*rows):
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE auto_cases(id INTEGER PRIMARY KEY,source_key TEXT,owner INTEGER,location INTEGER,day TEXT,appointment INTEGER,state TEXT,next_text TEXT)')
    db.execute("CREATE TABLE watch_reports(owner INTEGER,location INTEGER,state TEXT)")
    for r in rows:
        db.execute('INSERT INTO auto_cases(source_key,owner,location,day,appointment,state,next_text) VALUES (?,?,?,?,?,?,?)', r)
    return db


class FakeClient:
    def __init__(self, fail=None):
        self.sent, self.fail = [], fail

    async def __call__(self, request):
        if self.fail:
            raise self.fail
        self.sent.append((request.peer, request.msg_id, request.reaction[0].emoticon))


async def no_sleep(_):
    pass


class HeartTest(unittest.TestCase):
    def test_history_is_not_hearted_and_new_closed_report_is(self):
        db = db_with_cases(('group:-100:5', 1, 9, '2026-12-13', 11, 'done', 'old'))
        ensure_tables(db)
        with db:
            db.execute("INSERT INTO auto_cases(source_key,owner,location,day,appointment,state,next_text) VALUES ('group:-100:6',1,9,'2026-12-14',12,'done','x')")
            db.execute("INSERT INTO auto_cases(source_key,owner,location,day,appointment,state,next_text) VALUES ('group:-100:7',1,9,'2026-12-14',13,'needs_answer','x')")
        client = FakeClient()
        self.assertEqual(asyncio.run(heart_closed(client, db, {1}, sleep=no_sleep)), 1)
        self.assertEqual(client.sent, [(-100, 6, '❤')])
        self.assertEqual(asyncio.run(heart_closed(client, db, {1}, sleep=no_sleep)), 0)

    def test_failed_reaction_is_not_retried_but_flood_wait_is(self):
        from telethon import errors
        db = db_with_cases()
        ensure_tables(db)
        with db:
            db.execute("INSERT INTO auto_cases(source_key,owner,location,day,appointment,state,next_text) VALUES ('group:-100:6',1,9,'2026-12-14',12,'done','x')")
        flood = errors.FloodWaitError(request=None, capture=30)
        with self.assertRaises(errors.FloodWaitError):
            asyncio.run(heart_closed(FakeClient(flood), db, {1}, sleep=no_sleep))
        self.assertIsNone(db.execute('SELECT 1 FROM report_hearts').fetchone())
        asyncio.run(heart_closed(FakeClient(ValueError()), db, {1}, sleep=no_sleep))
        self.assertEqual(db.execute('SELECT state FROM report_hearts').fetchone()[0], 'failed:ValueError')

    def test_other_owner_is_ignored(self):
        db = db_with_cases()
        ensure_tables(db)
        with db:
            db.execute("INSERT INTO auto_cases(source_key,owner,location,day,appointment,state,next_text) VALUES ('group:-100:6',2,9,'2026-12-14',12,'done','x')")
        client = FakeClient()
        asyncio.run(heart_closed(client, db, {1}, sleep=no_sleep))
        self.assertEqual(client.sent, [])


class NameTest(unittest.TestCase):
    def test_first_name_with_ending(self):
        self.assertTrue(mentioned('Шахноза Каримова', ['13:00 шахнозы нет оплаты']))
        self.assertTrue(mentioned('Алёна', ['Алена 10:00']))
        self.assertFalse(mentioned('Бону', ['Гулрух 20:10 АБ 5#5']))
        self.assertFalse(mentioned('Ойгуль', ['Мойгульшан']))  # Not the start of a word.
        self.assertTrue(mentioned('Ли', []))  # Too short to prove absence.
        # Different spellings by admins and cosmetologists (14.12: wrongly marked no-show).
        self.assertTrue(mentioned('Гулайим', ['14:00 Гулейим акция 250 000']))
        self.assertTrue(mentioned('Езоз', ['Эзоз 12:00 разово']))
        self.assertTrue(mentioned('Durdonabonu', ['Имя: Дурдонабону / Время: 10:40']))
        self.assertTrue(mentioned('Дурдонабону', ['Durdonabonu 10:40']))
        self.assertFalse(mentioned('Азиза', ['Езоз 12:00']))  # Two consonants only: no fuzzy match.
        self.assertFalse(mentioned('Гулнора', ['Малика 10:00 акция']))


class DueDaysTest(unittest.TestCase):
    def test_deadline_and_start(self):
        night_close.PARAMETERS['night_no_show_from'] = '2026-12-14'
        self.assertEqual(due_days(datetime(2026, 12, 14, 22, 59)), [])
        self.assertEqual(due_days(datetime(2026, 12, 14, 23, 0)), [date(2026, 12, 14)])
        self.assertEqual(due_days(datetime(2026, 12, 15, 9, 0)), [date(2026, 12, 14)])


def appt(i, name, att=2, master=1, client=5):
    return SimpleNamespace(id=i, client_name=name, attendance=att, team_member_id=master, client_id=client,
                           deleted=False, dt=datetime(2026, 12, 14, 10, 0))


class FakeAlt:
    def __init__(self, appointments, fail=None):
        self.appointments, self.fail, self.marked = appointments, fail or {}, []

    async def working_masters(self, day):
        return {1: 'Мастер'}

    async def list_appointments(self, day):
        return self.appointments

    async def mark_no_show(self, a, statuses=(2,)):
        self.assertable = statuses
        if a.id in self.fail:
            raise self.fail[a.id]
        self.marked.append(a.id)


class Msg:
    def __init__(self, text, at):
        self.raw_text, self.date = text, at


class ChatClient:
    def __init__(self, texts):
        self.texts = texts

    def iter_messages(self, group, offset_date, reverse):
        async def gen():
            for t in self.texts:
                yield Msg(t, offset_date + timedelta(hours=12))
        return gen()


class NoShowTest(unittest.TestCase):
    def run_location(self, alt, texts, db=None):
        db = db or db_with_cases(('group:-100:6', 1, 9, '2026-12-14', 101, 'done', 'Мадина 10:00'))
        ensure_tables(db)
        notes = []

        async def notify(owner, text):
            notes.append(text)
        asyncio.run(mark_location(ChatClient(texts), db, 1, 9, date(2026, 12, 14), [-100], timezone(timedelta(hours=5)),
                                  notify, lambda location_id: alt))
        return db, notes

    def test_only_unreported_master_visits_are_marked(self):
        alt = FakeAlt([appt(101, 'Мадина'), appt(102, 'Бону'), appt(103, 'Зарина'), appt(104, 'Лола', att=1),
                       appt(105, 'Ева', master=99), appt(106, 'обед', client=0), appt(107, 'Нигора', att=0)])
        db, notes = self.run_location(alt, ['Зарина 12:00 Акция 250.000'])
        self.assertEqual(alt.marked, [102, 107])
        self.assertEqual(alt.assertable, (0, 2))
        self.assertIn('Бону', notes[0])
        self.assertIn('Зарина — имя есть в чате', notes[0])
        self.assertTrue(db.execute('SELECT 1 FROM night_no_show WHERE location=9').fetchone())

    def test_unknown_result_is_not_repeated(self):
        alt = FakeAlt([appt(102, 'Бону')], fail={102: RuntimeError()})
        db, notes = self.run_location(alt, [])
        self.assertEqual(db.execute('SELECT state FROM night_no_show_items').fetchone()[0], 'unknown')
        self.assertIn('результат неизвестен', notes[0])
        with db:
            db.execute('DELETE FROM night_no_show')
        alt2 = FakeAlt([appt(102, 'Бону')])
        _, notes = self.run_location(alt2, [], db)
        self.assertEqual(alt2.marked, [])
        self.assertIn('уже пробовал', notes[0])

    def test_unmatched_open_report_protects_the_client(self):
        db = db_with_cases(('group:-100:8', 1, 9, '2026-12-14', None, 'needs_answer', 'Бону 15:00 оплата?'))
        alt = FakeAlt([appt(102, 'Бону')])
        self.run_location(alt, [], db)
        self.assertEqual(alt.marked, [])


if __name__ == '__main__':
    unittest.main()
