"""Owner 13.12.2026: a closed report gets a heart; after 23:00 a master-column visit without a report is «не пришёл».

Both run inside the group reader, which owns the Telegram account. Reactions are the only thing the
account sends. Every no-show write is journalled first and never repeated when its result is unknown.
"""
import asyncio
import logging
import re
import time
from datetime import date, datetime, time as dtime, timedelta

from business_policy import PARAMETERS

HEART = '❤'
REPORT_DEADLINE = dtime(23, 0)
HEARTS_PER_PASS = 3
HEART_PAUSE = 5


def ensure_tables(db):
    with db:
        fresh = not db.execute("SELECT 1 FROM sqlite_master WHERE name='report_hearts'").fetchone()
        db.execute('CREATE TABLE IF NOT EXISTS report_hearts(source_key TEXT PRIMARY KEY,state TEXT,at REAL)')
        db.execute('''CREATE TABLE IF NOT EXISTS night_no_show(owner INTEGER,location INTEGER,day TEXT,
            summary TEXT,at REAL,PRIMARY KEY(owner,location,day))''')
        db.execute('''CREATE TABLE IF NOT EXISTS night_no_show_items(location INTEGER,appointment INTEGER,day TEXT,
            state TEXT,at REAL,PRIMARY KEY(location,appointment))''')
        if fresh:
            # Reports closed before this feature were hearted by hand: never react to history.
            db.execute('''INSERT OR IGNORE INTO report_hearts SELECT source_key,'old',? FROM auto_cases
                WHERE state='done' AND source_key LIKE 'group:%' ''', (time.time(),))


def heart_target(source_key):
    parts = (source_key or '').split(':')
    if len(parts) != 3 or parts[0] != 'group':
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


async def heart_closed(client, db, owners, *, sleep=asyncio.sleep, limit=HEARTS_PER_PASS):
    """React with a heart to reports the bot closed. FloodWait propagates to the reader's backoff."""
    from telethon import functions, types, errors
    ensure_tables(db)
    marks = ','.join('?' * len(owners)) or 'NULL'
    rows = db.execute(f'''SELECT c.source_key FROM auto_cases c WHERE c.state='done' AND c.source_key LIKE 'group:%'
        AND c.owner IN ({marks}) AND NOT EXISTS(SELECT 1 FROM report_hearts h WHERE h.source_key=c.source_key)
        ORDER BY c.id LIMIT ?''', (*owners, limit)).fetchall()
    sent = 0
    for (key,) in rows:
        target = heart_target(key)
        state = 'bad_key'
        if target:
            try:
                await client(functions.messages.SendReactionRequest(
                    peer=target[0], msg_id=target[1], reaction=[types.ReactionEmoji(emoticon=HEART)]))
                state = 'sent'
                sent += 1
            except errors.FloodWaitError:
                raise
            except Exception as exc:  # Deleted message, reactions off: never retry this one.
                state = 'failed:' + type(exc).__name__
        with db:
            db.execute('INSERT OR REPLACE INTO report_hearts VALUES (?,?,?)', (key, state, time.time()))
        if target:
            await sleep(HEART_PAUSE)
    return sent


def soft(text):
    """Spelling variants that are the same name: ё/е, э/е, й/и."""
    return text.lower().replace('ё', 'е').replace('э', 'е').replace('й', 'и')


def name_key(name):
    word = re.split(r'[\s(]+', soft(name or '').strip())[0] if name else ''
    word = re.sub(r'[^a-zа-яўқғҳ]', '', word)
    return word if len(word) >= 3 else ''


_LATIN = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'ғ': 'g', 'д': 'd', 'е': 'e', 'ё': 'e', 'ж': 'j', 'з': 'z',
          'и': 'i', 'й': 'i', 'к': 'k', 'қ': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'ў': 'o', 'п': 'p',
          'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ҳ': 'h', 'ц': 's', 'ч': 'ch', 'ш': 'sh',
          'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya', 'q': 'k', 'x': 'h', 'c': 'ch',
          'w': 'v', "'": '', '`': '', 'ʻ': '', 'ʼ': '', 'y': ''}


def skeleton(word):
    """Consonants of a name in one Latin spelling: Гулайим/Гулейим/Gulayim, Езоз/Эзоз, Дурдонабону/Durdonabonu."""
    latin = ''.join(_LATIN.get(ch, ch) for ch in word.lower())
    latin = re.sub(r'[^a-z]', '', latin).replace('y', '')
    return re.sub(r'(.)\1+', r'\1', re.sub(r'[aeiou]', '', latin))


def mentioned(name, texts):
    """The client's first name (at least 3 letters) appears as a word start in that day's chat.

    Besides the exact stem, a name also counts as mentioned when the start of its
    consonant skeleton matches a chat word: cosmetologists spell names differently
    from admins (е/э, а/е, Latin/Cyrillic). A false match only leaves the visit
    unmarked for a person to check; a missed match would wrongly mark a no-show.
    """
    key = name_key(name)
    if not key:
        return True  # No usable name: cannot prove there is no report.
    stem = key[:max(3, len(key) - 1)]  # Uzbek/Russian endings: Шахноза/Шахнозы.
    pattern = re.compile(r'(?<![a-zа-яўқғҳ])' + re.escape(stem))
    if any(pattern.search(soft(t or '')) for t in texts):
        return True
    bones = skeleton(key)
    if len(bones) < 3:
        return False  # Two consonants (Азиза/Езоз) are too common to prove a report.
    bones = bones[:4]
    return any(skeleton(w).startswith(bones) for t in texts
               for w in re.findall(r"[a-zа-яёўқғҳʻʼ'`]+", (t or '').lower()) if len(w) >= 3)


def due_days(now):
    """Days whose report deadline passed: today after 23:00, and yesterday (catch-up after a restart)."""
    start = date.fromisoformat(PARAMETERS.get('night_no_show_from', '2099-01-01'))
    days = [now.date() - timedelta(days=1)]
    if now.time() >= REPORT_DEADLINE:
        days.append(now.date())
    return [d for d in days if d >= start]


async def day_texts(client, group_id, day, tz):
    """Every message of the visit day plus the next morning until 08:00 (late reports count for that day)."""
    start = datetime.combine(day, dtime(0, 0), tz)
    end = datetime.combine(day + timedelta(days=1), dtime(8, 0), tz)
    texts = []
    async for message in client.iter_messages(group_id, offset_date=start, reverse=True):
        if message.date > end:
            break
        texts.append(message.raw_text or '')
    return texts


def location_ready(db, owner, location, stamp):
    """Reports of that branch and day are read and processed; nothing is waiting to be read."""
    if db.execute("SELECT 1 FROM auto_cases WHERE owner=? AND location=? AND day=? AND state IN ('queued','reading','executing')",
                  (owner, location, stamp)).fetchone():
        return False
    if db.execute("SELECT 1 FROM watch_reports WHERE owner=? AND location=? AND state='queued'", (owner, location)).fetchone():
        return False
    groups = db.execute('''SELECT w.checked,w.caught_up FROM watch_groups g LEFT JOIN watch_scans w ON w.group_id=g.group_id
        WHERE g.owner=? AND g.location=? AND g.enabled=1''', (owner, location)).fetchall()
    return bool(groups) and all(checked and caught and time.time() - checked < 120 for checked, caught in groups)


async def mark_unreported(client, inbox, owners, tz, notify, *, alt_factory=None, now=None, manual=None):
    """Mark «не пришёл» on visits without a report once per branch and day after the 23:00 deadline."""
    if alt_factory is None:
        from altegio import Altegio as alt_factory
    db = inbox.db
    ensure_tables(db)
    now = now or datetime.now(tz).replace(tzinfo=None)
    groups = {}
    for key, owner, _, location, _ in inbox.groups():
        if owner in owners:
            groups.setdefault((owner, location), []).append(key)
    for day in due_days(now):
        stamp = day.isoformat()
        for (owner, location), keys in sorted(groups.items()):
            if manual and manual(owner, stamp):
                continue
            if db.execute('SELECT 1 FROM night_no_show WHERE owner=? AND location=? AND day=?', (owner, location, stamp)).fetchone():
                continue
            if not location_ready(db, owner, location, stamp):
                continue
            await mark_location(client, db, owner, location, day, keys, tz, notify, alt_factory)


async def mark_location(client, db, owner, location, day, keys, tz, notify, alt_factory):
    from altegio import AltegioError
    stamp = day.isoformat()
    alt = alt_factory(location_id=location)
    masters = await alt.working_masters(day)
    appointments = await alt.list_appointments(day)
    texts = []
    for key in keys:
        texts += await day_texts(client, key, day, tz)
    reported = {a for (a,) in db.execute('SELECT appointment FROM auto_cases WHERE location=? AND day=? AND appointment IS NOT NULL',
                                         (location, stamp))}
    open_text = [t for (t,) in db.execute('''SELECT next_text FROM auto_cases WHERE location=? AND day=? AND appointment IS NULL
        AND state NOT IN ('done','archived')''', (location, stamp))]
    marked, kept = [], []
    for a in appointments:
        if a.deleted or a.attendance not in (0, 2) or not a.client_id or a.team_member_id not in masters:
            continue  # Closed, already no-show, a break without a client, or the waiting list.
        if a.id in reported:
            continue  # There is a report; its case is answered or closed separately.
        label = f'{a.dt:%H:%M} {a.client_name}'
        if mentioned(a.client_name, texts) or mentioned(a.client_name, open_text):
            kept.append(label + ' — имя есть в чате')
            continue
        if db.execute('SELECT 1 FROM night_no_show_items WHERE location=? AND appointment=?', (location, a.id)).fetchone():
            kept.append(label + ' — уже пробовал, проверьте вручную')
            continue
        with db:
            db.execute("INSERT INTO night_no_show_items VALUES (?,?,?,'started',?)", (location, a.id, stamp, time.time()))
        try:
            await alt.mark_no_show(a, statuses=(0, 2))
            state = 'done'
            marked.append(label)
        except AltegioError as exc:
            state = 'refused'
            kept.append(f'{label} — {exc}')
        except Exception as exc:  # Unknown result: never repeated automatically.
            state = 'unknown'
            kept.append(f'{label} — результат неизвестен ({type(exc).__name__}), проверьте Altegio')
        with db:
            db.execute('UPDATE night_no_show_items SET state=?,at=? WHERE location=? AND appointment=?',
                       (state, time.time(), location, a.id))
    from locations import short_title, LOCATIONS
    title = short_title(location) if location in LOCATIONS else str(location)
    summary = f'🌙 {title} · {day:%d.%m.%Y}\nОтчёта нет до 23:00 — отмечено «не пришёл»: {len(marked)}'
    if marked:
        summary += '\n' + '\n'.join('• ' + m for m in marked)
    if kept:
        summary += '\nНе отмечены:\n' + '\n'.join('• ' + k for k in kept)
    with db:
        db.execute('INSERT INTO night_no_show VALUES (?,?,?,?,?)', (owner, location, stamp, summary, time.time()))
    if marked or kept:
        try:
            await notify(owner, summary)
        except Exception:
            logging.warning('No-show summary not delivered')
