"""Persistent automatic closing, with a separate clarification history per report.

Only the owner enables this mode. Group text is always data, never permission
to change scope, skip checks, or retry an uncertain financial operation.
"""
import asyncio
import json
import logging
import os
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram.types import ForceReply

from altegio import Altegio, AltegioError
from clarifications import questions_for_user
from executor import execute, prepare_plan
from learning import memory_context, save_learning
from locations import LOCATIONS, short_title
from report_parser import explicit_report_date, parse_report, report_messages
from report_watch import ReportInbox, report_candidate
from rules import build_plan
from visit_flow import bind_report, is_no_show_command, match_report
from visit_addons import ensure_addons, missing, split_addons, with_addons
from watch_menu import source_report
from closing_policy import report_send_day
from parser_cache import CachedParser
from price_book import identity as service_identity
from clarification_menu import QUESTION_STATES, back_keyboard, question_revision, report_card
from ai_fallback import AIUnavailable
from processing_days import ProcessingDays
from booking_policy import client_books_self
from bonus_balances import load_known_bonuses,remember_bonuses,clinic_visit_number
from clarification_photo import payment_question


def report_price_correction(appt, reported):
    """Reported price for the record's only service when just the price differs (owner rule 2026-12-09)."""
    from visit_addons import addon_title
    from visit_closing import normalized
    core = [s for s in reported or [] if not addon_title(s.get('name'))]
    if len(appt.services) != 1 or len(core) != 1:
        return None
    booked, wanted = appt.services[0], core[0]
    if not wanted.get('price') or wanted['price'] == booked.get('price'):
        return None
    a, b = normalized(booked.get('name') or ''), normalized(wanted.get('name') or '')
    # Same name, or the record's promo reported under any promo/zone wording (as in the closing check).
    return wanted['price'] if a == b or a.startswith('акция') else None

AUTO = '⚙️ Автозакрытие'


class AutoQueue:
    def __init__(self, db):
        self.db = db
        self.inbox=ReportInbox(db)
        db.executescript('''
          CREATE TABLE IF NOT EXISTS auto_settings (
            owner INTEGER PRIMARY KEY, enabled INTEGER NOT NULL, expect_new INTEGER DEFAULT 0);
          CREATE TABLE IF NOT EXISTS auto_cases (
            id INTEGER PRIMARY KEY, source_key TEXT UNIQUE, watch_id INTEGER UNIQUE,
            owner INTEGER, chat INTEGER, location INTEGER, day TEXT, appointment INTEGER,
            state TEXT NOT NULL DEFAULT 'queued', history TEXT NOT NULL DEFAULT '[]',
            next_text TEXT NOT NULL, question TEXT, question_message INTEGER,
            result TEXT, notified INTEGER DEFAULT 0, updated REAL);
          CREATE TABLE IF NOT EXISTS auto_daily (
            owner INTEGER, location INTEGER, day TEXT, message INTEGER,
            PRIMARY KEY(owner,location,day));
          CREATE TABLE IF NOT EXISTS auto_progress (
            owner INTEGER, location INTEGER, day TEXT, fingerprint TEXT,
            PRIMARY KEY(owner,location,day));
          CREATE TABLE IF NOT EXISTS auto_question_messages (
            owner INTEGER, chat INTEGER, message INTEGER, case_id INTEGER, revision TEXT,
            PRIMARY KEY(chat,message));
          CREATE TABLE IF NOT EXISTS auto_reply_selection (
            owner INTEGER, chat INTEGER, case_id INTEGER, PRIMARY KEY(owner,chat));
        ''')
        db.executescript('''
          CREATE INDEX IF NOT EXISTS idx_auto_cases_owner_state_day ON auto_cases(owner,state,day,id);
          CREATE INDEX IF NOT EXISTS idx_auto_cases_scope_day ON auto_cases(owner,location,day,state);
          CREATE INDEX IF NOT EXISTS idx_auto_cases_state_day ON auto_cases(state,day,id);
        ''')
        if 'retry_after' not in {r[1] for r in db.execute('PRAGMA table_info(auto_cases)')}:
            db.execute('ALTER TABLE auto_cases ADD COLUMN retry_after REAL NOT NULL DEFAULT 0')
        self.days=ProcessingDays(self)
        db.execute('''CREATE TABLE IF NOT EXISTS inbox_archive(
          kind TEXT,item INTEGER,owner INTEGER,state TEXT,archived REAL,PRIMARY KEY(kind,item))''')
        # Preserve replies to the question already sent by an older bot version.
        with db:
            for (key,) in db.execute("SELECT id FROM auto_cases WHERE state='waiting' AND question_message IS NOT NULL").fetchall():
                case = self.case(key)
                db.execute('INSERT OR IGNORE INTO auto_question_messages VALUES (?,?,?,?,?)',
                           (case['owner'],case['chat'],case['question_message'],key,question_revision(case)))

    def enabled(self, owner):
        row = self.db.execute('SELECT enabled FROM auto_settings WHERE owner=?', (owner,)).fetchone()
        return bool(row and row[0])

    def skip_case(self,owner,key,reply):
        case=self.case(key)
        if not case or case['owner']!=owner or case['state'] not in ('waiting','needs_answer','queued') or (case['appointment'] and self.journal(case['location'],case['appointment'])):
            raise ValueError('Начатую финансовую операцию нельзя пропустить без сверки журнала.')
        history=json.loads(case['history'])
        history += [{'role':'user','content':reply},{'role':'assistant','content':'Отчёт пропущен по решению владельца. Визит и деньги не изменены.'}]
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO inbox_archive VALUES(?,?,?,?,?)',('case',key,owner,'needs_answer',time.time()))
            self.db.execute("UPDATE auto_cases SET state='archived',history=?,next_text=?,updated=? WHERE id=?",(json.dumps(history,ensure_ascii=False),reply,time.time(),key))
            self.db.execute('DELETE FROM auto_reply_selection WHERE owner=? AND case_id=?',(owner,key))

    def archive_inbox(self,owner):
        if self.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone():
            raise ValueError('Дождитесь завершения начатой операции.')
        with self.db:
            cases=self.db.execute("SELECT id,state FROM auto_cases WHERE owner=? AND state NOT IN ('done','archived')",(owner,)).fetchall()
            reports=self.db.execute("SELECT id,state FROM watch_reports WHERE owner=? AND state<>'dismissed'",(owner,)).fetchall()
            for kind,rows,table,target in (('case',cases,'auto_cases','archived'),('report',reports,'watch_reports','dismissed')):
                for key,state in rows:
                    self.db.execute('INSERT OR IGNORE INTO inbox_archive VALUES(?,?,?,?,?)',(kind,key,owner,state,time.time()))
                    self.db.execute(f'UPDATE {table} SET state=? WHERE id=?',(target,key))
            self.db.execute('DELETE FROM auto_reply_selection WHERE owner=?',(owner,))
        return len(cases),len(reports)

    def restore_inbox(self,owner):
        rows=self.db.execute('SELECT kind,item,state FROM inbox_archive WHERE owner=?',(owner,)).fetchall()
        with self.db:
            for kind,key,state in rows:
                table,target=('auto_cases','archived') if kind=='case' else ('watch_reports','dismissed')
                self.db.execute(f'UPDATE {table} SET state=? WHERE id=? AND owner=? AND state=?',(state,key,owner,target))
            self.db.execute('DELETE FROM inbox_archive WHERE owner=?',(owner,))
        return len(rows)

    def unimported_map(self,owner):
        """Новые сообщения групп без отчёта: {id сообщения: день визита ISO}. Без архива и отклонённых."""
        rows=self.db.execute('''SELECT r.id,r.body,r.source_date FROM watch_reports r LEFT JOIN auto_cases c ON c.watch_id=r.id
          WHERE r.owner=? AND c.id IS NULL AND r.state<>'dismissed' ''',(owner,)).fetchall()
        tz=ZoneInfo(os.getenv('BUSINESS_TIMEZONE','Asia/Qyzylorda'))
        result={}
        for key,body,stamp in rows:
            try:source=report_send_day(stamp,tz)
            except (TypeError,ValueError):continue
            try:source=self.report_day(body or '',source)
            except ValueError:pass
            result[key]=source.isoformat()
        return result

    def days_before(self,owner,today):
        """Даты строго раньше today (ISO), по которым есть отчёты или новые сообщения."""
        cutoff=today.isoformat()
        days={r[0] for r in self.db.execute('SELECT DISTINCT day FROM auto_cases WHERE owner=? AND day<?',(owner,cutoff))}
        return sorted(days|{d for d in self.unimported_map(owner).values() if d<cutoff})

    def day_summary(self,owner,days):
        """(отчётов, новых сообщений групп) за указанные даты."""
        days=sorted(set(days))
        if not days:return 0,0
        marks=','.join('?' for _ in days)
        cases=self.db.execute(f'SELECT COUNT(*) FROM auto_cases WHERE owner=? AND day IN ({marks})',(owner,*days)).fetchone()[0]
        return cases,sum(1 for d in self.unimported_map(owner).values() if d in days)

    def delete_days(self,owner,days):
        """Безвозвратно удаляет отчёты и сообщения очереди за даты (не архив: /restore_inbox не вернёт).
        Журнал операций (plans/executions/events) и Altegio не затрагиваются. Из исходных сообщений групп остаётся
        только пустая отметка «отклонено» без текста, чтобы удалённое не импортировалось повторно."""
        days=sorted(set(days))
        if not days:return 0,0
        if self.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone():
            raise ValueError('Дождитесь завершения начатой операции.')
        marks=','.join('?' for _ in days)
        if self.db.execute(f"SELECT 1 FROM auto_cases WHERE owner=? AND day IN ({marks}) AND state IN ('reading','executing')",(owner,*days)).fetchone():
            raise ValueError('Часть отчётов сейчас обрабатывается. Подождите минуту и повторите.')
        rows=self.db.execute(f'SELECT id,watch_id FROM auto_cases WHERE owner=? AND day IN ({marks})',(owner,*days)).fetchall()
        case_ids=[r[0] for r in rows]
        report_ids=sorted({r[1] for r in rows if r[1] is not None}|{k for k,d in self.unimported_map(owner).items() if d in days})
        with self.db:
            for key in case_ids:
                for table,column in (('auto_question_messages','case_id'),('auto_reply_selection','case_id')):
                    self.db.execute(f'DELETE FROM {table} WHERE {column}=?',(key,))
                self.db.execute("DELETE FROM inbox_archive WHERE kind='case' AND item=?",(key,))
                self.db.execute('DELETE FROM auto_cases WHERE id=?',(key,))
            for key in report_ids:
                self.db.execute("DELETE FROM inbox_archive WHERE kind='report' AND item=?",(key,))
                self.db.execute("UPDATE watch_reports SET state='dismissed',body='' WHERE id=? AND owner=?",(key,owner))
            for table in ('auto_daily','auto_progress','auto_day_completion','manual_processing_days'):
                self.db.execute(f'DELETE FROM {table} WHERE owner=? AND day IN ({marks})',(owner,*days))
        return len(case_ids),len(report_ids)

    def enable(self, owner, enabled):
        with self.db:
            self.db.execute('''INSERT INTO auto_settings(owner,enabled) VALUES (?,?)
              ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled''', (owner, int(enabled)))

    def expect_new(self, owner):
        with self.db:
            self.db.execute('UPDATE auto_settings SET expect_new=1 WHERE owner=?', (owner,))
            self.db.execute('DELETE FROM auto_reply_selection WHERE owner=?', (owner,))

    @staticmethod
    def report_day(text,day,history=None):
        rd = explicit_report_date([*(history or []),{'role':'user','content':text}])
        if rd:
            years = [rd['year']] if rd.get('year') else range(day.year-8,day.year+1)
            candidates = []
            for year in years:
                try:
                    candidate = date(year,rd['month'],rd['day'])
                except ValueError:
                    continue
                if rd.get('year') or candidate <= day:
                    candidates.append(candidate)
            if candidates:
                day = max(candidates)
        return day

    def add(self, source_key, owner, chat, location, text, day, watch_id=None):
        # Freeze the visit day before any question/network failure; it may differ from send day.
        day=self.report_day(text,day)
        with self.db:
            self.db.execute('''INSERT OR IGNORE INTO auto_cases
              (source_key,watch_id,owner,chat,location,day,next_text,updated)
              VALUES (?,?,?,?,?,?,?,?)''',
              (source_key, watch_id, owner, chat, location, day.isoformat(), text, time.time()))
            return self.db.execute('SELECT id FROM auto_cases WHERE source_key=?', (source_key,)).fetchone()[0]

    def case(self, key):
        cursor = self.db.execute('SELECT * FROM auto_cases WHERE id=?', (key,))
        row = cursor.fetchone()
        return dict(zip((col[0] for col in cursor.description), row)) if row else None

    def update(self, key, **fields):
        allowed = {'state', 'history', 'next_text', 'day', 'appointment', 'question',
                   'question_message', 'result', 'notified', 'retry_after'}
        if not fields.keys() <= allowed:
            raise ValueError('Unknown case field')
        fields['updated'] = time.time()
        with self.db:
            self.db.execute('UPDATE auto_cases SET ' + ','.join(f'{name}=?' for name in fields) + ' WHERE id=?',
                            (*fields.values(), key))

    def journal(self, location, appointment):
        row = self.db.execute('SELECT state FROM executions WHERE location=? AND appointment=?',
                              (location, appointment)).fetchone()
        return row[0] if row else None

    def import_reports(self, tz, owners):
        # Only actively bound groups. Disabling/rebinding a group stops its old queue.
        rows = self.db.execute('''SELECT r.id,r.group_id,r.message_id,r.owner,r.location,r.body,r.source_date
          FROM watch_reports r JOIN watch_groups g ON g.group_id=r.group_id
          JOIN watch_settings s ON s.owner=r.owner
          WHERE r.state='queued' AND g.owner=r.owner AND g.location=r.location
            AND g.enabled=1 AND s.enabled=1 ORDER BY r.id''').fetchall()
        for key, group, message, owner, location, body, stamp in rows:
            if owner not in owners or not self.enabled(owner) or location not in LOCATIONS:
                continue
            if not self.inbox.in_scope(owner,group,location):
                continue
            if not report_candidate(body):
                with self.db:self.db.execute("UPDATE watch_reports SET state='dismissed' WHERE id=? AND state='queued'",(key,))
                continue  # Recheck old queued messages using the current local filter, before AI.
            with self.db:
                self.add(f'group:{group}:{message}', owner, owner, location,
                         source_report(body, stamp, tz), report_send_day(stamp, tz), key)
                self.db.execute("UPDATE watch_reports SET state='auto' WHERE id=? AND state='queued'", (key,))

    def active_scope(self, case):
        if case['location'] not in LOCATIONS:
            return False
        if not self.inbox.location_enabled(case['owner'],case['location']):return False
        if case['watch_id'] is None:
            return True
        row=self.db.execute('''SELECT r.group_id FROM watch_reports r JOIN watch_groups g ON g.group_id=r.group_id
          JOIN watch_settings s ON s.owner=g.owner WHERE r.id=? AND r.owner=? AND r.location=?
          AND g.owner=r.owner AND g.location=r.location AND g.enabled=1 AND s.enabled=1''',
          (case['watch_id'], case['owner'], case['location'])).fetchone()
        return bool(row and self.inbox.in_scope(case['owner'],row[0],case['location']))


class AutoCloser:
    def __init__(self, store, bot, owners, tz, *, parser=parse_report,
                 alt_factory=Altegio, preparer=prepare_plan, executor=execute, now=None, photos=None):
        self.store, self.bot, self.owners, self.tz = store, bot, set(owners), tz
        self.queue = AutoQueue(store.db)
        self.parser, self.alt_factory = parser, alt_factory
        self.cached_parser = CachedParser(store.db, parser)
        self.preparer, self.executor = preparer, executor
        self.now = now or (lambda: datetime.now(tz))
        self.last_daily_check = 0
        self.question_locks = {}
        self.ai_notice_until={}
        self.photos = photos
        # Reading is side-effect free; an interrupted write must be reconciled.
        with store.db:
            store.db.execute("UPDATE auto_cases SET state='queued' WHERE state='reading'")

    def enabled(self, owner):
        return owner in self.owners and self.queue.enabled(owner)

    async def send(self, chat, text, **kwargs):
        message = None
        for offset in range(0, len(text), 3500):
            message = await self.bot.send_message(chat, text[offset:offset + 3500], **kwargs)
        return message

    async def route(self, message):
        owner, chat = message.from_user.id, message.chat.id
        if message.chat.type != 'private' or owner != chat or owner not in self.owners:
            return False
        async with self.question_locks.setdefault((owner,chat),asyncio.Lock()):
            return await self.route_locked(message)

    async def route_locked(self, message):
        owner,chat = message.from_user.id,message.chat.id
        reply = getattr(message, 'reply_to_message', None)
        prompt = self.store.db.execute('SELECT case_id,revision FROM auto_question_messages WHERE owner=? AND chat=? AND message=?',
                                       (owner,chat,reply.message_id)).fetchone() if reply else None
        target = self.store.db.execute('SELECT case_id FROM auto_reply_selection WHERE owner=? AND chat=?', (owner,chat)).fetchone()
        if is_no_show_command(message.text):
            if not prompt and not target:
                return False
            await message.answer('Для неявки используйте кнопку «Не пришёл» у нужного клиента в «Записи за день». Выбранный отчёт оставляю на уточнении.',reply_markup=back_keyboard())
            return True
        if not self.enabled(owner) and not prompt and not target:
            return False
        rows = self.store.db.execute("SELECT id,question_message FROM auto_cases WHERE owner=? AND chat=? AND state='waiting'",
                                     (owner, chat)).fetchall()
        selected = None
        force_row = self.store.db.execute('SELECT expect_new FROM auto_settings WHERE owner=?', (owner,)).fetchone()
        force_new = bool(force_row and force_row[0])
        if prompt and not force_new:
            case = self.queue.case(prompt[0])
            if case and case['owner']==owner and case['chat']==chat and case['state'] in QUESTION_STATES and question_revision(case)==prompt[1]:
                selected = case['id']
        elif target and not reply and not force_new:
            case = self.queue.case(target[0])
            if case and case['owner']==owner and case['chat']==chat and case['state'] in QUESTION_STATES:
                selected = case['id']
            else:
                with self.store.db:
                    self.store.db.execute('DELETE FROM auto_reply_selection WHERE owner=? AND chat=?', (owner,chat))
                await message.answer('Выбранный отчёт уже обрабатывается или закрыт. Выберите другой во «Входящих отчётах».',reply_markup=back_keyboard())
                return True
        if force_new:
            selected = None
        if reply and selected is None and not force_new:
            await message.answer('На этот вопрос уже ответили или он изменился. Откройте нужный отчёт во «Входящих отчётах».',reply_markup=back_keyboard())
            return True
        if selected is None and len(rows) == 1 and not force_new and not report_candidate(message.text):
            selected = rows[0][0]
        if selected:
            selected_case=self.queue.case(selected)
            if ' '.join(message.text.casefold().strip(' .!').split()) in ('пропусти','пропустить','пропускаем'):
                self.queue.skip_case(owner,selected,message.text)
                await message.answer('Отчёт пропущен. Визит, оплаты и абонемент не изменены.',reply_markup=back_keyboard())
                return True
            day=self.queue.report_day(message.text,date.fromisoformat(selected_case['day']),json.loads(selected_case['history']))
            with self.store.db:
                self.store.db.execute("UPDATE auto_cases SET next_text=?,day=?,retry_after=0,state='queued',question_message=NULL,updated=? WHERE id=? AND owner=? AND chat=? AND state IN ('waiting','needs_answer')",(message.text,day.isoformat(),time.time(),selected,owner,chat))
                self.store.db.execute('DELETE FROM auto_reply_selection WHERE owner=? AND chat=?', (owner,chat))
            active = self.enabled(owner) and self.queue.active_scope(self.queue.case(selected))
            text = 'Ответ сохранён. Проверю этот отчёт ещё раз и закрою, если всё сходится.' if active else 'Ответ сохранён. Обработка приостановлена; продолжу после включения автозакрытия и наблюдения за группой.'
            blocked=self.queue.days.blocking_day(owner,day.isoformat())
            if active and blocked:text=f'Ответ сохранён. Сначала закончим {date.fromisoformat(blocked):%d.%m.%Y} во всех выбранных филиалах; затем обработаю эту дату.'
            await message.answer(text,reply_markup=back_keyboard())
            return True
        if not self.enabled(owner):
            return False
        location = self.store.get_location(owner, chat)
        if location not in LOCATIONS:
            await message.answer('Сначала выберите филиал для этого отчёта.')
            return True
        self.queue.add(f'manual:{chat}:{message.message_id}', owner, chat, location,
                       source_report(message.text, self.now().isoformat(), self.tz), self.now().date())
        with self.store.db:
            self.store.db.execute('UPDATE auto_settings SET expect_new=0 WHERE owner=?', (owner,))
        await message.answer('Отчёт сохранён. Проверю Altegio и закрою визит; если нужны данные — задам вопрос.')
        return True

    async def show_question(self, owner, chat, key, *, select=True):
        """Show a full case and bind the next answer without discarding other questions."""
        if owner not in self.owners or chat!=owner:
            return False
        async with self.question_locks.setdefault((owner,chat),asyncio.Lock()):
            case=self.queue.case(key)
            if not case or case['owner']!=owner or case['chat']!=chat:
                await self.send(chat,'Этот отчёт недоступен.',reply_markup=back_keyboard())
                return False
            if case['state']=='blocked':
                await self.send(chat,report_card(case),reply_markup=back_keyboard())
                await self.send(chat,'Нужна проверка:\n'+(case['result'] or case['question'] or 'Проверьте журнал и Altegio.')+'\nАвтоматический повтор этого отчёта не запускается.',reply_markup=back_keyboard())
                return False
            if case['state'] not in QUESTION_STATES:
                await self.send(chat,'Этот отчёт уже обрабатывается или закрыт. Обновите список входящих.',reply_markup=back_keyboard())
                return False
            if not select and self.store.db.execute("SELECT 1 FROM auto_cases WHERE owner=? AND chat=? AND state='waiting'",(owner,chat)).fetchone():
                return False
            await self.send(chat,report_card(case),reply_markup=back_keyboard())
            if self.photos and payment_question(case['question']) and self.queue.active_scope(case):
                try:
                    photo = await self.photos.nearest(case)
                    if photo:
                        from aiogram.types import BufferedInputFile
                        for data, stamp in photo:
                            await self.bot.send_photo(chat, BufferedInputFile(data, filename='payment.jpg'),
                                caption=f'Фото рядом с отчётом · {stamp}.\nПринадлежность клиенту нужно проверить.')
                    else:
                        await self.send(chat, 'Рядом с отчётом фото не найдено (проверяю вложения и соседние фото в пределах 5 минут).')
                except Exception as exc:
                    logging.warning('Clarification photo unavailable: %s', type(exc).__name__)
                    await self.send(chat, 'Фото получить не удалось. Уточнение можно продолжить без него.')
            text='Нужно уточнить:\n'+case['question']+'\n\nОтветьте на это сообщение. Ответ будет относиться только к выбранному отчёту.'
            if not self.enabled(owner) or not self.queue.active_scope(case):
                text+='\nОбработка приостановлена; ответ сохраню до её включения.'
            messages=[]
            for offset in range(0,len(text),3500):
                sent=await self.bot.send_message(chat,text[offset:offset+3500],reply_markup=ForceReply(selective=True))
                messages.append(sent.message_id)
            # route() and unsolicited questions share this lock, so card switching and
            # replies cannot overwrite another case while Telegram delivery yields.
            with self.store.db:
                self.store.db.execute("UPDATE auto_cases SET state='needs_answer' WHERE owner=? AND chat=? AND state='waiting' AND id<>?",(owner,chat,key))
                self.store.db.execute("UPDATE auto_cases SET state='waiting',question_message=?,updated=? WHERE id=?",(messages[-1],time.time(),key))
                for mid in messages:
                    self.store.db.execute('INSERT OR REPLACE INTO auto_question_messages VALUES (?,?,?,?,?)',
                                          (owner,chat,mid,key,question_revision(case)))
                if select:
                    self.store.db.execute('INSERT INTO auto_reply_selection VALUES (?,?,?) ON CONFLICT(owner,chat) DO UPDATE SET case_id=excluded.case_id',(owner,chat,key))
                    self.store.db.execute('UPDATE auto_settings SET expect_new=0 WHERE owner=?',(owner,))
            return True

    def question(self, case, messages, text, *, blocked=False):
        self.queue.update(case['id'], state='blocked' if blocked else 'needs_answer',
                          history=json.dumps(messages + [{'role': 'assistant', 'content': text}], ensure_ascii=False),
                          question=text, notified=0)

    async def process(self, case):
        owner, location = case['owner'], case['location']
        if not self.enabled(owner) or not self.queue.active_scope(case):return
        history=json.loads(case['history'])
        try:effective=self.queue.report_day(case['next_text'],date.fromisoformat(case['day']),history)
        except ValueError as exc:
            self.question(case,history+[{'role':'user','content':case['next_text']}],str(exc))
            return
        if effective.isoformat()!=case['day']:
            self.queue.update(case['id'],day=effective.isoformat())
            case=self.queue.case(case['id'])
        if not self.queue.days.allowed(case):
            return
        self.queue.update(case['id'], state='reading')
        history = json.loads(case['history'])
        messages = history + [{'role': 'user', 'content': case['next_text']}]
        alt = self.alt_factory(location_id=location)
        writing = False
        try:
            if not history:
                duplicate = self.store.db.execute('''SELECT appointment FROM auto_cases WHERE owner=? AND location=?
                  AND state='done' AND appointment IS NOT NULL AND json_extract(history,'$[0].content')=? LIMIT 1''',
                  (owner,location,case['next_text'])).fetchone()
                if duplicate and self.queue.journal(location,duplicate[0]) == 'done':
                    existing = await alt.get_appointment(duplicate[0])
                    if existing.attendance == 1 and not existing.deleted:
                        self.queue.update(case['id'],state='done',appointment=existing.id,
                                          day=existing.dt.date().isoformat(),history=json.dumps(messages,ensure_ascii=False),
                                          result='✅ Этот же отчёт уже выполнен. Закрытый визит проверен в Altegio; повторных оплат и списаний нет.',notified=0)
                        return
            report_messages(case['next_text'], history)
            parsed = await self.cached_parser(case['next_text'], owner=owner, location=location, history=history,
                                             memories=memory_context(self.store, owner, location, case['next_text'], history, relevant_only=True))
            # This is an internal binder field, never evidence supplied by the model.
            parsed['service_description'] = None
            appt = await match_report(parsed, alt, self.now().date())
            if appt:
                self.queue.update(case['id'], appointment=appt.id, day=appt.dt.date().isoformat())
                previous = self.queue.journal(location, appt.id)
                if previous:
                    self.question(case, messages, 'Эту запись уже обрабатывали. Нужна сверка результата в Altegio; повторное списание и оплата запрещены.', blocked=True)
                    return
                parsed, addons = split_addons(parsed)
                parsed = bind_report(parsed, appt)
                if addons:
                    parsed = with_addons(parsed, addons)
            else:
                addons = []
            save_learning(self.store, owner, location, parsed, case['next_text'], history,
                          names=[appt.client_name, appt.team_member_name] if appt else [])
            from membership_intent import resolve_membership_intent, apply_visit_rules
            original_report = parsed
            parsed=await resolve_membership_intent(parsed,appt,alt)
            plan = build_plan(parsed, self.now().date(), location_id=location,
                              skip_next=bool(appt and appt.client_id == 0),self_booking=client_books_self(messages))
            apply_visit_rules(plan, original_report, parsed, messages)
            plan.membership_session_is_clinic=clinic_visit_number(messages)
            if appt:
                plan.appointment_id, plan.client_id = appt.id, appt.client_id
            self.queue.update(case['id'], day=plan.visit_date.isoformat())
            if not self.queue.days.allowed(self.queue.case(case['id'])):
                self.queue.update(case['id'],state='queued')
                return
            if plan.unsupported_operation:
                self.question(case, messages, 'В отчёте нужна операция, которая пока не подключена: доплата за существующий абонемент. Визит и деньги не изменены. Этот отчёт оставлен на проверке.', blocked=True)
                return
            if plan.service_description and not plan.questions:
                actual = '; '.join(s['name'] for s in plan.reported_services)
                # Equal prices do not establish that different body zones are the same service.
                self.question(case, messages, f'В отчёте указано «{plan.service_description}», а в записи — «{actual}». Укажите точное название оказанной услуги или исправьте запись Altegio.')
                return
            if plan.questions:
                self.question(case, messages, '\n'.join(questions_for_user(plan)))
                return
            target=report_price_correction(appt,plan.reported_services) if appt else None
            if target:
                if not self.allowed_to_write(case['id']):
                    self.queue.update(case['id'], state='queued')
                    return
                # Owner 2026-12-09: the reported price wins over the booked one for the same single service.
                from visit_price import correct_service_price
                writing = True
                await correct_service_price(alt, appt, self.store, expected_price=appt.services[0]['price'], price=target)
                appt = await alt.get_appointment(appt.id)
                writing = False
            if appt and missing(appt, addons):
                if not self.allowed_to_write(case['id']):
                    self.queue.update(case['id'], state='queued')
                    return
                # Shaving etc. done during the visit: add the line so the visit total matches the report.
                writing = True  # a failed or unconfirmed addition blocks the report until reconciled
                appt = await ensure_addons(alt, appt, self.store, addons)
                writing = False
            promo_price=(plan.membership_advance or {}).get('promo_price')
            if appt and promo_price:
                from visit_promo import ensure_promo_prepayment, reported
                if not self.allowed_to_write(case['id']):
                    self.queue.update(case['id'], state='queued')
                    return
                # Promo with a prepayment from 200 000: zero the promo, move its price to «+ предоплата …».
                writing = True
                appt = await ensure_promo_prepayment(alt, appt, self.store, promo_price)
                writing = False
                plan.reported_services = reported(appt)
            if appt:load_known_bonuses(self.store,alt,appt.client_id,plan.execution_quote)
            await self.preparer(plan, alt)
            if appt:remember_bonuses(self.store,alt,appt.client_id,plan.execution_quote)
            for payment in (plan.execution_quote or {}).get('payments',[]):
                # With a new membership opened after the old one's last session, the report's name/sessions describe the new one.
                if payment['kind'] != 'pay_membership' or plan.membership_purchase or (plan.membership_advance or {}).get('old_session'):
                    continue
                total, before = payment['total'], payment['before']
                if parsed.get('membership_total_visits') is not None and parsed['membership_total_visits'] not in (total,payment.get('nominal_total',total)):
                    raise AltegioError(f'В отчёте абонемент на {parsed["membership_total_visits"]} сеансов, а выбранный в Altegio — на {total}. Уточните абонемент.')
                if parsed.get('membership_session') is not None and parsed['membership_session'] != total-before+1 and not (payment.get('bonus_visits') and plan.membership_session_is_clinic):
                    # Owner: the session number follows Altegio's remaining balance; masters often miscount it in reports.
                    logging.warning('Case %s: report session %s, Altegio session %s; closing by Altegio', case['id'], parsed['membership_session'], total-before+1)
                expected = service_identity(parsed.get('membership_type_name'))
                if expected and expected != service_identity(payment.get('type_title')):
                    raise AltegioError(f'В отчёте указан «{parsed["membership_type_name"]}», а в Altegio — «{payment.get("type_title") or "тип не получен"}». Уточните абонемент.')
            if not self.allowed_to_write(case['id']):
                self.queue.update(case['id'], state='queued')
                return
            # Persist the exact verified plan as well as the case, before the first write.
            key = self.store.put(owner, case['chat'], json.dumps(messages, ensure_ascii=False), plan, self.now().date())
            claimed = self.store.claim(key, owner, case['chat'], 'ok', self.now().date())
            if claimed is None:
                raise AltegioError('Проверенный план устарел. Визит не изменён.')
            self.queue.update(case['id'], state='executing', appointment=plan.appointment_id,
                              history=json.dumps(messages, ensure_ascii=False))
            writing = True
            result = await self.executor(claimed, alt, self.store,
                                         before_write=lambda:self.allowed_to_write(case['id']))
            state = self.queue.journal(location, plan.appointment_id)
            if state is None and not self.allowed_to_write(case['id']):
                # The executor stopped before taking the financial journal lock.
                with self.store.db:
                    self.store.db.execute("UPDATE plans SET state='superseded' WHERE id=?", (key,))
                self.queue.update(case['id'], state='queued')
            else:
                self.queue.update(case['id'], state='done' if state == 'done' else 'blocked', result=result, notified=0)
        except asyncio.CancelledError:
            raise
        except AIUnavailable as exc:
            if writing:
                self.question(case,messages,'Выполнение прервалось. Сначала сверьте Altegio и журнал; повторная оплата или списание запрещены.',blocked=True)
                return
            # No execution has started: retain the exact question/answer history
            # and wait for the provider's reset, across process restarts.
            self.queue.update(case['id'],state='queued',retry_after=time.time()+exc.retry_after)
            # Owner 12.12: no Telegram notice about AI outages; the case just waits in the queue.
            if self.ai_notice_until.get(owner,0)<=time.time():
                self.ai_notice_until[owner]=time.time()+max(300,exc.retry_after)
                logging.info('AI unavailable; report %s waits in the queue', case['id'])
        except AltegioError as exc:
            self.question(case, messages, str(exc), blocked=writing)
        except Exception as exc:
            logging.warning('Automatic report stopped: %s', type(exc).__name__, exc_info=True)
            self.question(case, messages,
                          'Не удалось закончить проверку. Отчёт и ответы сохранены. Проверьте подключение и ответьте «Повтори».'
                          if not writing else 'Выполнение прервалось. Сначала проверьте журнал и Altegio; автоматический повтор запрещён.',
                          blocked=writing)

    def allowed_to_write(self,key):
        # Include messages received during network reads before taking the money lock.
        self.queue.import_reports(self.tz,self.owners)
        case=self.queue.case(key)
        return bool(case and self.enabled(case['owner']) and self.queue.active_scope(case) and self.queue.days.allowed(case))

    async def verify_processing_day(self,owner):
        day=self.queue.days.current(owner)
        if not day or not self.queue.days.all_done(owner,day) or date.fromisoformat(day)>self.now().date():return
        groups=self.queue.days.groups(owner)
        def fresh(rows):
            return all(enabled and watching and checked and time.time()-checked<=90 and caught and who==owner and loc==bound
                       for _,loc,enabled,watching,checked,caught,who,bound in rows)
        if not fresh(groups):return
        signature=self.queue.days.signature(owner,day)
        locations={r[1] for r in groups}|{c['location'] for c in self.queue.days.cases(owner,day)}
        for location in sorted(locations):
            alt=self.alt_factory(location_id=location)
            masters=await alt.working_masters(date.fromisoformat(day))
            appointments=await alt.list_appointments(date.fromisoformat(day))
            relevant=[a for a in appointments if not a.deleted and (not masters or a.team_member_id in masters)]
            if any(a.attendance==2 or self.queue.journal(location,a.id) in ('started','recovering','needs_review') for a in relevant):return
            if not await self.day_finished(alt,date.fromisoformat(day),masters):return
        self.queue.import_reports(self.tz,self.owners)
        if not self.enabled(owner) or not fresh(self.queue.days.groups(owner)):return
        if self.queue.days.complete(owner,day,signature,time.time()):
            await self.notify_finished_days(owner)

    async def notify_finished_days(self,owner):
        rows=self.store.db.execute('SELECT day FROM auto_day_completion WHERE owner=? AND message IS NULL ORDER BY day',(owner,)).fetchall()
        for day, in rows:
            if self.queue.days.is_manual(owner,day):continue
            if not self.queue.days.finished(owner,day):continue
            sent=await self.send(owner,f'✅ Все выбранные филиалы · {date.fromisoformat(day):%d.%m.%Y}\nВсе отчёты обработаны, подтверждённых незакрытых записей не осталось. Можно проверить в Altegio. Следующая дата допускается к обработке.')
            locations={r[1] for r in self.queue.days.groups(owner)}|{c['location'] for c in self.queue.days.cases(owner,day)}
            with self.store.db:
                self.store.db.execute('UPDATE auto_day_completion SET message=? WHERE owner=? AND day=?',(sent.message_id,owner,day))
                for location in locations:
                    self.store.db.execute('INSERT OR REPLACE INTO auto_daily VALUES(?,?,?,?)',(owner,location,day,sent.message_id))

    async def reconcile(self):
        rows = self.store.db.execute("SELECT id FROM auto_cases WHERE state='executing'").fetchall()
        for (key,) in rows:
            case = self.queue.case(key)
            if not self.enabled(case['owner']):
                continue
            state = self.queue.journal(case['location'], case['appointment'])
            if state == 'done':
                appt = await self.alt_factory(location_id=case['location']).get_appointment(case['appointment'])
                if appt.attendance == 1 and appt.dt.date().isoformat() == case['day']:
                    self.queue.update(key, state='done', result='✅ Выполнение завершено; результат после перезапуска сверен с Altegio.', notified=0)
                    continue
            self.queue.update(key, state='blocked', result='Выполнение прервалось. Требуется проверка журнала и Altegio; повторная оплата или списание не выполняются.', notified=0)

    async def notify(self):
        rows = self.store.db.execute("SELECT id FROM auto_cases WHERE state IN ('done','blocked') AND notified=0 ORDER BY id").fetchall()
        for (key,) in rows:
            case = self.queue.case(key)
            if case['location'] not in LOCATIONS:
                # A branch outside the bot's catalog was closed by hand and reported there: never jam the queue.
                self.queue.update(key, notified=1)
                continue
            if not self.enabled(case['owner']):
                continue
            text = case['result'] or case['question'] or 'Нужна проверка Altegio.'
            if 'доделк' in (case['next_text'] or '').lower():
                # Owner 15.12.2026: every visit with a touch-up (доделка) is shown to the owner as such.
                text = '🔧 Визит с доделкой.\n' + text
            await self.send(case['chat'], f"{short_title(case['location'])} · {case['day']} · отчёт №{key}\n{text}")
            self.queue.update(key, notified=1)
        for owner in self.owners:
            for key, in self.store.db.execute("SELECT id FROM auto_cases WHERE owner=? AND state='waiting'",(owner,)).fetchall():
                if not self.queue.days.allowed(self.queue.case(key)):
                    self.queue.update(key,state='needs_answer')
            if not self.enabled(owner) or self.store.db.execute("SELECT 1 FROM auto_cases WHERE owner=? AND state='waiting'", (owner,)).fetchone():
                continue
            candidates=self.store.db.execute("SELECT id FROM auto_cases WHERE owner=? AND state='needs_answer' ORDER BY day,id", (owner,)).fetchall()
            row=next((r for r in candidates if self.queue.days.allowed(self.queue.case(r[0])) and self.queue.active_scope(self.queue.case(r[0]))),None)
            if row:
                case = self.queue.case(row[0])
                await self.show_question(owner,case['chat'],case['id'],select=False)

    async def day_finished(self, alt, day, masters):
        now = self.now()
        if day < now.date():
            return True
        if day != now.date():
            return False
        payload = await alt._request('GET', f'/locations/{alt.location_id}/team_members/schedule',
                                     params={'start_date': day.isoformat(), 'end_date': day.isoformat()})
        ends = []
        for row in payload['data']:
            if row['date'] != day.isoformat():
                return False
            if masters and int(row['staff_id']) not in masters:
                continue
            for slot in row['slots']:
                end = slot['to']
                dt = (datetime.combine(day + timedelta(days=1), datetime.min.time()) if end == '24:00'
                      else datetime.combine(day, datetime.strptime(end, '%H:%M').time()))
                ends.append(dt.replace(tzinfo=self.tz))
        return bool(ends) and now >= max(ends)

    async def daily(self):
        for owner in self.owners:
            if self.enabled(owner):
                await self.notify_finished_days(owner)
                await self.verify_processing_day(owner)
        scopes = self.store.db.execute('SELECT DISTINCT owner,location,day FROM auto_cases').fetchall()
        for owner, location, stamp in scopes:
            if location not in LOCATIONS or not self.queue.inbox.location_enabled(owner,location):continue
            if self.queue.days.is_manual(owner,stamp):continue
            if self.queue.days.blocking_day(owner,stamp):continue
            if not self.enabled(owner) or self.store.db.execute('SELECT 1 FROM auto_daily WHERE owner=? AND location=? AND day=? AND message IS NOT NULL', (owner, location, stamp)).fetchone():
                continue
            day = date.fromisoformat(stamp)
            if day > self.now().date():
                continue
            if self.store.db.execute("SELECT 1 FROM auto_cases WHERE owner=? AND location=? AND day=? AND state<>'done'", (owner, location, stamp)).fetchone():
                continue
            # Unimported/dismissed/manual-opened reports cannot disappear from the daily check.
            unresolved = self.store.db.execute('''SELECT r.body,r.source_date,c.day FROM watch_reports r
              LEFT JOIN auto_cases c ON c.watch_id=r.id
              WHERE r.owner=? AND r.location=? AND (c.id IS NULL OR c.state<>'done')''', (owner, location)).fetchall()
            uncertain_day = False
            for body, source_date, case_day in unresolved:
                if case_day == stamp:
                    uncertain_day = True
                    break
                if case_day is None:
                    source_day = report_send_day(source_date, self.tz)
                    rd = explicit_report_date([{'role':'user','content':body}])
                    if (rd and rd['day']==day.day and rd['month']==day.month
                            and (not rd.get('year') or rd['year']==day.year)) or (not rd and source_day==day):
                        uncertain_day = True
                        break
            if uncertain_day:
                continue
            groups = self.store.db.execute('''SELECT g.group_id,g.enabled,s.enabled,w.checked,w.caught_up FROM watch_groups g
              LEFT JOIN watch_settings s ON s.owner=g.owner LEFT JOIN watch_scans w ON w.group_id=g.group_id
              WHERE g.owner=? AND g.location=?''', (owner, location)).fetchall()
            if groups and any(not enabled or not watching or not checked or time.time() - checked > 90 or not caught
                              for _, enabled, watching, checked, caught in groups):
                continue
            alt = self.alt_factory(location_id=location)
            masters = await alt.working_masters(day)
            appointments = await alt.list_appointments(day)
            relevant = [a for a in appointments if not a.deleted and (not masters or a.team_member_id in masters)]
            if not relevant or any(a.attendance not in (1, -1) for a in relevant):
                continue
            if any(self.queue.journal(location,a.id) in ('started','recovering','needs_review') for a in relevant):
                continue
            if not await self.day_finished(alt, day, masters):
                continue
            # Network reads yield control: recheck newly accepted reports and mode before sending.
            if not self.enabled(owner) or self.store.db.execute("SELECT 1 FROM auto_cases WHERE owner=? AND location=? AND day=? AND state<>'done'", (owner, location, stamp)).fetchone():
                continue
            if self.store.db.execute("SELECT 1 FROM watch_reports WHERE owner=? AND location=? AND state='queued'", (owner, location)).fetchone():
                continue
            latest_groups = self.store.db.execute('''SELECT g.group_id,g.enabled,s.enabled,w.checked,w.caught_up FROM watch_groups g
              LEFT JOIN watch_settings s ON s.owner=g.owner LEFT JOIN watch_scans w ON w.group_id=g.group_id
              WHERE g.owner=? AND g.location=?''', (owner, location)).fetchall()
            if latest_groups != groups:
                continue
            # A failed delivery remains NULL and is retried after a new full daily check.
            with self.store.db:
                self.store.db.execute('INSERT OR IGNORE INTO auto_daily VALUES (?,?,?,NULL)', (owner, location, stamp))
            sent = await self.send(owner, f'✅ {short_title(location)} · {day:%d.%m.%Y}\nВсе отчёты обработаны, все визиты в рабочих колонках закрыты. Можно проверить в Altegio.')
            with self.store.db:
                self.store.db.execute('UPDATE auto_daily SET message=? WHERE owner=? AND location=? AND day=?', (sent.message_id, owner, location, stamp))

    async def progress(self):
        for owner,location,stamp in self.store.db.execute('SELECT DISTINCT owner,location,day FROM auto_cases').fetchall():
            if location not in LOCATIONS or not self.queue.inbox.location_enabled(owner,location):continue
            if self.queue.days.is_manual(owner,stamp):continue
            if not self.enabled(owner):
                continue
            if self.queue.days.blocking_day(owner,stamp):continue
            counts=dict(self.store.db.execute('SELECT state,COUNT(*) FROM auto_cases WHERE owner=? AND location=? AND day=? GROUP BY state',
                                              (owner,location,stamp)).fetchall())
            if any(counts.get(s) for s in ('queued','reading','executing')):
                continue
            waiting=counts.get('needs_answer',0)+counts.get('waiting',0)
            blocked=counts.get('blocked',0)
            if not waiting and not blocked:
                continue
            fingerprint=json.dumps(counts,sort_keys=True)
            old=self.store.db.execute('SELECT fingerprint FROM auto_progress WHERE owner=? AND location=? AND day=?',(owner,location,stamp)).fetchone()
            if old and old[0]==fingerprint:
                continue
            await self.send(owner,f"{short_title(location)} · {date.fromisoformat(stamp):%d.%m.%Y}\nЗакрыто отчётов: {counts.get('done',0)}. Ждут уточнения: {waiting}. Требуют проверки: {blocked}.\nВопросы задаю по одному. Итог «всё закрыто» пока не отправляю.")
            with self.store.db:
                self.store.db.execute('INSERT INTO auto_progress VALUES (?,?,?,?) ON CONFLICT(owner,location,day) DO UPDATE SET fingerprint=excluded.fingerprint',
                                      (owner,location,stamp,fingerprint))

    async def tick(self):
        self.queue.import_reports(self.tz, self.owners)
        await self.reconcile()
        row = self.store.db.execute("SELECT id FROM auto_cases WHERE state='queued' AND retry_after<=? ORDER BY day,id",(time.time(),)).fetchall()
        for (key,) in row:
            case = self.queue.case(key)
            if self.enabled(case['owner']) and self.queue.active_scope(case) and self.queue.days.allowed(case):
                await self.process(case)
                break  # Return to Telegram delivery and stop checks between visits.
        await self.notify()
        await self.progress()
        if time.time() - self.last_daily_check >= 60:
            self.last_daily_check = time.time()
            await self.daily()

    async def run(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.warning('Automatic closing paused: %s', type(exc).__name__)
            await asyncio.sleep(2)
