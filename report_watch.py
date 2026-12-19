"""Локальная очередь отчётов. Чтение выбранных групп, без отправки от аккаунта."""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from telegram_account import TelegramFolderError, folder_groups

ROOT = Path(__file__).resolve().parent


def save_folder(folder_id, name, groups):
    from dataclasses import asdict
    target = ROOT / 'data/telegram_folder.json'
    target.parent.mkdir(exist_ok=True)
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps({'folder_id': folder_id, 'folder_name': name,
                                    'groups': [asdict(g) for g in groups]}, ensure_ascii=False), encoding='utf-8')
    temporary.replace(target)


def report_candidate(text):
    if not isinstance(text, str) or not 10 <= len(text) <= 12000:
        return False
    value = text.casefold().replace('ё', 'е')
    if re.match(r'^\s*/[a-z][a-z0-9_]*(?:@\w+)?(?:\s|$)',value):
        return False
    if (re.match(r'^\s*сколько\b[^\n?]{0,80}\b(?:оплат|заплат|внес)',value)
            and not re.search(r'\b(?:[01]?\d|2[0-3]):[0-5]\d\b|(?:имя|клиент|время)\s*:',value)
            # A dotted time must occupy its own line, not be part of a date or amount.
            and not re.search(r'^[ \t]*(?:[01]?\d|2[0-3])\.[0-5]\d[ \t]*\r?$',value,re.M)):
        return False  # A question about an earlier payment is not a new visit report.
    if re.search(r'^\s*(?:план\s+продаж\s+на\s+день|работаем\s+с\s+этим\s+прайсом)\b',value):
        return False  # Объявления в группе не задают правила обработки визитов.
    if re.search(r'количество\s*клиентов|кол(?:-во|\.)\s*клиентов|расходники|новые\s+клиенты|итог\s+(?:дня|смены|кассы)|итого\s+в\s+кассе|взаиморасч[её]т|^\s*всего\s*:',value,re.M):
        return False  # Итог смены, а не отчёт по одному клиенту.
    if len([line for line in value.splitlines() if line.strip()])<2 and not re.search(r'\b(?:[01]?\d|2[0-3]):[0-5]\d\b',value):
        return False
    # Owner 2026-12-09: «След запись/прием», «Аб 1/7», «Всё оплачено», «Остаток» are visit reports too.
    markers = [r'след(?:ующ(?:ая|ий|ее))?\.?\s*(?:сеанс|визит|приход|оплат|процедур|запис|при[её]м|посещ)',
               r'\b(?:оплат|оплач|проплат|налич|перевод|итого|общ\s*:|залог|предоплат|остат|с\s+депозит)',
               r'\b(?:по\s*аб|абонемент|без\s*аб|по\s*акци|аб\b|\d+\s*[сc]\s+\S+\s*/\s*\d+|\d+\s*сеанс|последний\s+сеанс)', r'\d[\d .]{3,}']
    return sum(bool(re.search(pattern, value)) for pattern in markers) >= 2


class ReportInbox:
    def __init__(self, db):
        self.db = db
        db.executescript('''
          CREATE TABLE IF NOT EXISTS watch_groups (
            group_id INTEGER PRIMARY KEY, owner INTEGER, title TEXT, location INTEGER,
            cursor INTEGER, enabled INTEGER NOT NULL DEFAULT 1);
          CREATE TABLE IF NOT EXISTS watch_settings (owner INTEGER PRIMARY KEY, enabled INTEGER);
          CREATE TABLE IF NOT EXISTS ignored_locations(owner INTEGER,location INTEGER,PRIMARY KEY(owner,location));
          CREATE TABLE IF NOT EXISTS watch_scope_settings (owner INTEGER PRIMARY KEY, locked INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS watch_scope (
            owner INTEGER,group_id INTEGER,location INTEGER,PRIMARY KEY(owner,group_id));
          CREATE TABLE IF NOT EXISTS watch_reports (
            id INTEGER PRIMARY KEY, group_id INTEGER, message_id INTEGER, owner INTEGER,
            location INTEGER, body TEXT, source_date TEXT, state TEXT DEFAULT 'queued',
            UNIQUE(group_id,message_id));
          CREATE INDEX IF NOT EXISTS idx_watch_reports_scope_state ON watch_reports(owner,location,state);
          CREATE TABLE IF NOT EXISTS watch_scans (
            group_id INTEGER PRIMARY KEY, checked REAL, caught_up INTEGER DEFAULT 0);
        ''')

    def bind(self, owner, group_id, title, location):
        if not self.in_scope(owner,group_id,location):
            raise ValueError('Эта группа или её филиал не входят в выбранный список наблюдения.')
        with self.db:
            previous = self.db.execute('SELECT owner FROM watch_groups WHERE group_id=?', (group_id,)).fetchone()
            if previous and previous[0] != owner:
                raise ValueError('Группа уже настроена другим администратором.')
            self.db.execute('''INSERT INTO watch_groups VALUES (?,?,?,?,NULL,1)
                ON CONFLICT(group_id) DO UPDATE SET title=excluded.title, location=excluded.location,
                cursor=NULL,enabled=1''', (group_id,owner,title,location))
            self.db.execute('DELETE FROM watch_scans WHERE group_id=?', (group_id,))

    def location_enabled(self,owner,location):
        return not self.db.execute('SELECT 1 FROM ignored_locations WHERE owner=? AND location=?',(owner,location)).fetchone()

    def ignore_locations(self,owner,locations):
        with self.db:
            self.db.executemany('INSERT OR IGNORE INTO ignored_locations VALUES(?,?)',[(owner,loc) for loc in locations])
            for loc in locations:
                self.db.execute('UPDATE watch_groups SET cursor=NULL WHERE owner=? AND location=?',(owner,loc))
                self.db.execute('DELETE FROM watch_scans WHERE group_id IN (SELECT group_id FROM watch_groups WHERE owner=? AND location=?)',(owner,loc))

    def in_scope(self,owner,group_id,location=None):
        if location is None:
            row=self.db.execute('SELECT location FROM watch_groups WHERE owner=? AND group_id=?',(owner,group_id)).fetchone()
            if row:location=row[0]
        if location is not None and not self.location_enabled(owner,location):return False
        locked=self.db.execute('SELECT locked FROM watch_scope_settings WHERE owner=?',(owner,)).fetchone()
        if not locked or not locked[0]:return True
        row=self.db.execute('SELECT location FROM watch_scope WHERE owner=? AND group_id=?',(owner,group_id)).fetchone()
        return bool(row and (location is None or row[0]==location))

    def lock_scope(self,owner,mapping):
        if not mapping or any(type(g) is not int or type(loc) is not int or g>=0 or loc<=0 for g,loc in mapping.items()):
            raise ValueError('Нужен точный непустой список групп и филиалов.')
        for group,location in mapping.items():
            if self.db.execute('SELECT owner,location FROM watch_groups WHERE group_id=?',(group,)).fetchone()!=(owner,location):
                raise ValueError('Сначала сохраните проверенную привязку каждой группы.')
        with self.db:
            self.db.execute('DELETE FROM watch_scope WHERE owner=?',(owner,))
            self.db.executemany('INSERT INTO watch_scope VALUES(?,?,?)',[(owner,g,loc) for g,loc in mapping.items()])
            self.db.execute('INSERT INTO watch_scope_settings VALUES(?,1) ON CONFLICT(owner) DO UPDATE SET locked=1',(owner,))
            self.db.execute('''UPDATE watch_groups SET enabled=0,cursor=NULL WHERE owner=? AND NOT EXISTS(
                SELECT 1 FROM watch_scope s WHERE s.owner=watch_groups.owner AND s.group_id=watch_groups.group_id AND s.location=watch_groups.location)''',(owner,))

    def enable(self, owner, enabled):
        with self.db:
            self.db.execute('INSERT INTO watch_settings VALUES (?,?) ON CONFLICT(owner) DO UPDATE SET enabled=excluded.enabled', (owner,int(enabled)))
            if not enabled:
                self.db.execute('UPDATE watch_groups SET cursor=NULL WHERE owner=?', (owner,))
                self.db.execute('DELETE FROM watch_scans WHERE group_id IN (SELECT group_id FROM watch_groups WHERE owner=?)', (owner,))

    def groups(self):
        return self.db.execute('''SELECT g.group_id,g.owner,g.title,g.location,g.cursor FROM watch_groups g
            JOIN watch_settings s ON s.owner=g.owner WHERE g.enabled=1 AND s.enabled=1
            AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=g.owner AND i.location=g.location)
            AND (NOT EXISTS(SELECT 1 FROM watch_scope_settings p WHERE p.owner=g.owner AND p.locked=1)
              OR EXISTS(SELECT 1 FROM watch_scope p WHERE p.owner=g.owner AND p.group_id=g.group_id AND p.location=g.location))''').fetchall()

    def cursor(self, group_id, value, owner, location):
        with self.db:
            self.db.execute('''UPDATE watch_groups SET cursor=? WHERE group_id=? AND owner=? AND location=? AND enabled=1
                AND EXISTS(SELECT 1 FROM watch_settings s WHERE s.owner=watch_groups.owner AND s.enabled=1)''', (value,group_id,owner,location))

    def accept(self, group, message):
        key,owner,_,location,_ = group
        if not self.in_scope(owner,key,location):return False
        text = message.raw_text or ''
        with self.db:
            active=self.db.execute('''SELECT g.owner,g.location,g.cursor FROM watch_groups g JOIN watch_settings s ON s.owner=g.owner
                WHERE g.group_id=? AND g.enabled=1 AND s.enabled=1''',(key,)).fetchone()
            if not active or active[:2]!=(owner,location) or active[2] is None:
                return False
            if report_candidate(text):
                self.db.execute('''INSERT OR IGNORE INTO watch_reports
                    (group_id,message_id,owner,location,body,source_date) VALUES (?,?,?,?,?,?)''',
                    (key,message.id,owner,location,text,message.date.isoformat()))
            self.db.execute('UPDATE watch_groups SET cursor=MAX(cursor,?) WHERE group_id=?', (message.id,key))
        return True

    def queued(self, owner, limit=20):
        rows=self.db.execute('''SELECT id,location,body,source_date,group_id FROM watch_reports
            WHERE owner=? AND state='queued' ORDER BY id''', (owner,)).fetchall()
        return [r[:4] for r in rows if self.in_scope(owner,r[4],r[1])][:limit]

    def open(self, owner, key):
        scope=self.db.execute('SELECT group_id,location FROM watch_reports WHERE id=? AND owner=?',(key,owner)).fetchone()
        if not scope or not self.in_scope(owner,*scope):return None
        with self.db:
            row = self.db.execute("SELECT location,body,source_date FROM watch_reports WHERE id=? AND owner=? AND state='queued'", (key,owner)).fetchone()
            if row:
                self.db.execute("UPDATE watch_reports SET state='opened' WHERE id=? AND owner=?", (key,owner))
            return row

    def dismiss(self, owner, key):
        with self.db:
            self.db.execute("UPDATE watch_reports SET state='dismissed' WHERE id=? AND owner=? AND state='queued'", (key,owner))


async def scan_once(client, inbox, folder_name='МЫ', allowed=None, entity_cache=None):
    with inbox.db:
        for key,owner,*_ in inbox.groups():
            if allowed is None or owner in allowed:
                inbox.db.execute('INSERT INTO watch_scans VALUES (?,0,0) ON CONFLICT(group_id) DO UPDATE SET caught_up=0', (key,))
    try:
        selected={g[0] for g in inbox.groups() if allowed is None or g[1] in allowed}
        folder_id, groups = await folder_groups(client, folder_name,entity_cache=entity_cache,group_ids=selected)
    except TelegramFolderError:
        # Папка удалена/опустела/заменена широкой категорией: старую область
        # не возобновляем молча после её восстановления. Нужна новая привязка.
        with inbox.db:
            for key,owner,*_ in inbox.groups():
                if allowed is None or owner in allowed:
                    inbox.db.execute('UPDATE watch_groups SET enabled=0,cursor=NULL WHERE group_id=?',(key,))
        raise
    save_folder(folder_id, folder_name, groups)
    scope = {g.id for g in groups}
    for group in inbox.groups():
        key,owner,_,location,cursor = group
        if allowed is not None and owner not in allowed:
            continue
        if key not in scope:
            with inbox.db:
                inbox.db.execute('UPDATE watch_groups SET enabled=0,cursor=NULL WHERE group_id=?', (key,))
            continue
        if cursor is None:
            latest = await client.get_messages(key, limit=1)
            inbox.cursor(key, latest[0].id if latest else 0,owner,location)
            with inbox.db:
                inbox.db.execute('UPDATE watch_scans SET checked=?,caught_up=1 WHERE group_id=?', (time.time(),key))
            continue  # Первое подключение/включение: только будущие сообщения.
        count, accepted = 0, True
        async for message in client.iter_messages(key, min_id=cursor, reverse=True, limit=100):
            count += 1
            if not inbox.accept(group, message):  # Сначала очередь на диске, затем курсор.
                accepted = False
                break
        with inbox.db:
            inbox.db.execute('UPDATE watch_scans SET checked=?,caught_up=? WHERE group_id=?', (time.time(),int(accepted and count<100),key))
        try:
            await recheck_edited(client, inbox, group)
        except Exception as exc:
            logging.warning('Edited reports recheck paused: %s', type(exc).__name__)


EDIT_RECHECK_INTERVAL = 300
EDIT_WATCH_UNTIL_HOUR = 9  # Owner 19.12.2026: a day's reports are watched for edits until 09:00 of the next day.
_edit_checked = {}


def edit_window_start(now=None):
    import os
    from datetime import datetime, time as dtime, timedelta
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(os.getenv('BUSINESS_TIMEZONE', 'Asia/Tashkent'))
    local = datetime.fromtimestamp(now if now is not None else time.time(), tz)
    day = local.date() - timedelta(days=1) if local.hour < EDIT_WATCH_UNTIL_HOUR else local.date()
    return datetime.combine(day, dtime(0, 0), tz).timestamp()


async def recheck_edited(client, inbox, group, limit=60, *, force=False):
    """Owner 19.12.2026: masters post a photo first and add the report text later by editing it
    (Мина/Мадина Навои, Фазилат Gold). The cursor already passed such a message, so edited
    messages of the current work day (yesterday's until 09:00) are read again: a missing report is queued; a changed text of a not yet closed case is re-read."""
    key,owner,_,location,cursor = group
    if cursor is None or not inbox.in_scope(owner,key,location):
        return
    now = time.time()
    if not force and now - _edit_checked.get(key, 0) < EDIT_RECHECK_INTERVAL:
        return
    _edit_checked[key] = now
    start = edit_window_start(now)
    async for message in client.iter_messages(key, limit=limit):
        if message.date.timestamp() < start:
            break
        if not message.edit_date or message.id > cursor:
            continue
        text = message.raw_text or ''
        if not report_candidate(text):
            continue
        row = inbox.db.execute('SELECT id,body FROM watch_reports WHERE group_id=? AND message_id=?', (key,message.id)).fetchone()
        with inbox.db:
            if row is None:
                inbox.db.execute('''INSERT OR IGNORE INTO watch_reports
                    (group_id,message_id,owner,location,body,source_date) VALUES (?,?,?,?,?,?)''',
                    (key,message.id,owner,location,text,message.date.isoformat()))
                logging.info('Edited report queued: %s/%s', key, message.id)
                continue
            if (row[1] or '') == text:
                continue
            inbox.db.execute('UPDATE watch_reports SET body=? WHERE id=?', (text,row[0]))
            if inbox.db.execute("SELECT 1 FROM sqlite_master WHERE name='auto_cases'").fetchone():
                changed = inbox.db.execute("""UPDATE auto_cases SET next_text=?,state='queued',history='[]',question=NULL,
                    retry_after=0,updated=? WHERE source_key=? AND state IN ('needs_answer','blocked','queued')""",
                    (text,now,f'group:{key}:{message.id}')).rowcount
                logging.info('Edited report re-read: %s/%s case requeued=%s', key, message.id, changed)


def auto_owners(db, allowed):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='auto_settings'").fetchone():
        return set()
    return {o for (o,) in db.execute('SELECT owner FROM auto_settings WHERE enabled=1') if o in allowed}


async def night_pass(client, store, inbox, bot, allowed, last_night, *, interval=300):
    """Owner 13.12.2026: heart on closed reports; after 23:00 «не пришёл» for visits without a report.
    Only for owners with automatic closing on. Failures here never stop reading the groups."""
    import os
    from zoneinfo import ZoneInfo
    from telethon import errors
    from night_close import heart_closed, mark_unreported
    owners = auto_owners(store.db, allowed)
    if not owners:
        return last_night
    try:
        await heart_closed(client, store.db, owners)
    except errors.FloodWaitError:
        raise
    except Exception as exc:
        logging.warning('Report hearts paused: %s', type(exc).__name__)
    if time.time() - last_night < interval:
        return last_night
    def manual(owner, day):
        return store.db.execute("SELECT 1 FROM sqlite_master WHERE name='manual_processing_days'").fetchone() and \
            store.db.execute('SELECT 1 FROM manual_processing_days WHERE owner=? AND day=?', (owner, day)).fetchone()
    try:
        await mark_unreported(client, inbox, owners, ZoneInfo(os.getenv('BUSINESS_TIMEZONE', 'Asia/Qyzylorda')),
                              lambda owner, text: bot.send_message(owner, text), manual=manual)
    except errors.FloodWaitError:
        raise
    except Exception as exc:
        logging.warning('Night no-show paused: %s', type(exc).__name__)
    try:
        # Owner 17.12.2026: admin prepayments from the «Предоплаты» groups → quick sales on «Мика».
        from admin_prepay import run_pass
        async def notify_all(text):
            for owner in owners:
                await bot.send_message(owner, text[:4000])
        await run_pass(client, store.db, ZoneInfo(os.getenv('BUSINESS_TIMEZONE', 'Asia/Qyzylorda')), notify_all)
    except errors.FloodWaitError:
        raise
    except Exception as exc:
        logging.warning('Admin prepayments paused: %s', type(exc).__name__)
    return time.time()


async def run_watcher(store, bot, allowed, *, photos=None):
    import os
    from telethon import TelegramClient, errors
    inbox = ReportInbox(store.db)
    client = None
    last_error = None
    counts = {}
    entity_cache={}
    last_night = 0
    try:
        while True:
            active=[]
            try:
                backoff=ROOT/'data/telegram_watch_backoff.json'
                if backoff.exists():
                    remaining=json.loads(backoff.read_text())['until']-datetime.now(timezone.utc).timestamp()
                    if remaining>0:
                        await asyncio.sleep(min(remaining,60))
                        continue
                # Сообщения аккаунта никогда не отправляются; даже подключение
                # выполняется лишь после явного включения через личный чат бота.
                active = [g for g in inbox.groups() if g[1] in allowed]
                if active:
                    if client is None:
                        api_id = int(os.getenv('TELEGRAM_API_ID','0'))
                        api_hash = os.getenv('TELEGRAM_API_HASH','').strip()
                        if not api_id or not api_hash or not (ROOT/'data/telegram-user.session').is_file():
                            raise ValueError('Личный Telegram ещё не подключён.')
                        client = TelegramClient(str(ROOT/'data/telegram-user'),api_id,api_hash,
                            receive_updates=False,request_retries=0,connection_retries=1,
                            flood_sleep_threshold=0,device_model='Asus VivoBook S 15',app_version='15')
                        await client.connect()
                        if not await client.is_user_authorized():
                            raise ValueError('Требуется повторный вход в личный Telegram.')
                    if photos is not None: photos.client = client
                    await scan_once(client,inbox,os.getenv('TELEGRAM_REPORT_FOLDER','МЫ'),allowed,entity_cache)
                    last_error = None
                    last_night = await night_pass(client,store,inbox,bot,allowed,last_night)
                    for owner in {g[1] for g in active}:
                        rows = inbox.queued(owner,100)
                        newest = max((r[0] for r in rows),default=0)
                        if newest > counts.get(owner,0):
                            auto_table=inbox.db.execute("SELECT 1 FROM sqlite_master WHERE name='auto_settings'").fetchone()
                            auto=inbox.db.execute('SELECT enabled FROM auto_settings WHERE owner=?',(owner,)).fetchone() if auto_table else None
                            if auto and auto[0]:
                                counts[owner]=newest
                                continue
                            from aiogram.types import InlineKeyboardMarkup,InlineKeyboardButton
                            await bot.send_message(owner,f'Из групп поступили новые отчёты. В очереди: {len(rows)}. Откройте «Входящие отчёты».',
                                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='📥 Входящие отчёты',callback_data='watch:inbox')]]))
                        counts[owner]=max(newest,counts.get(owner,0))
                elif client is not None:
                    if photos is not None: photos.client = None
                    await client.disconnect()
                    client=None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if photos is not None: photos.client = None
                # Не печатаем исключения Telegram: они могут содержать контакты.
                logging.warning('Group reader paused: %s',type(exc).__name__)
                label=type(exc).__name__
                if label != last_error:
                    for owner in {g[1] for g in active if g[1] in allowed}:
                        try:
                            await bot.send_message(owner,'Чтение групп временно остановлено. Проверьте подключение Telegram и папку «МЫ». Визиты автоматически не менялись.')
                        except Exception:
                            pass
                last_error=label
                if client is not None:
                    await client.disconnect()
                    client=None
                if isinstance(exc, errors.FloodWaitError):
                    # FloodWait переживает перезапуск процесса: сохраняем срок.
                    until=datetime.now(timezone.utc).timestamp()+exc.seconds
                    (ROOT/'data/telegram_watch_backoff.json').write_text(json.dumps({'until':until}),encoding='utf-8')
            await asyncio.sleep(30)
    finally:
        if photos is not None: photos.client = None
        if client is not None:
            await client.disconnect()
