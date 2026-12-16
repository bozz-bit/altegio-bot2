"""Import all group messages of one day into the bot queue and create auto cases (no AI, no Altegio writes).
Run from the bot folder while the bot is stopped: python import_day.py 2026-12-16"""
import asyncio, json, os, sys
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv(Path(os.getcwd()) / '.env')
from telethon import TelegramClient
from storage import Store
from report_watch import ReportInbox
from auto_closing import AutoQueue

DAY = date.fromisoformat(sys.argv[1])
TZ = ZoneInfo(os.getenv('BUSINESS_TIMEZONE', 'Asia/Qyzylorda'))
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else None

async def main():
    store = Store(os.getenv('BOT_DB_PATH', 'data/bot.sqlite3'))
    inbox, queue = ReportInbox(store.db), AutoQueue(store.db)
    allowed = [int(x) for x in os.getenv('ALLOWED_USER_IDS', '').split(',') if x.strip()]
    owner = int(os.getenv('TELEGRAM_REPORT_OWNER_ID', '0') or '0') or allowed[0]
    start = datetime(DAY.year, DAY.month, DAY.day, tzinfo=TZ)
    c = TelegramClient('data/telegram-user', int(os.getenv('TELEGRAM_API_ID')), os.getenv('TELEGRAM_API_HASH').strip(),
                       receive_updates=False, request_retries=2, connection_retries=2, flood_sleep_threshold=60,
                       device_model='Asus VivoBook S 15', app_version='15')
    await c.connect(); assert await c.is_user_authorized()
    stats = {}
    for key, g_owner, title, location, _ in inbox.groups():
        before = await c.get_messages(key, limit=1, offset_date=start)
        cur = before[0].id if before else 0
        with store.db:
            store.db.execute('UPDATE watch_groups SET cursor=? WHERE group_id=?', (cur, key))
        group = (key, g_owner, title, location, cur)
        seen = 0
        async for m in c.iter_messages(key, min_id=cur, reverse=True, limit=1000):
            if m.date.astimezone(TZ).date() != DAY:
                if m.date.astimezone(TZ).date() > DAY: break
                continue
            seen += 1
            inbox.accept(group, m)
        stats[title] = seen
        await asyncio.sleep(0.5)
    await c.disconnect()
    queue.import_reports(TZ, {owner})
    cases = store.db.execute("SELECT id,location,day,state,next_text FROM auto_cases WHERE owner=? ORDER BY location,id", (owner,)).fetchall()
    print('messages per group:', json.dumps(stats, ensure_ascii=False))
    print('reports queued:', store.db.execute("SELECT state,count(*) FROM watch_reports GROUP BY state").fetchall())
    print('cases:', len(cases), 'by day:', store.db.execute("SELECT day,count(*) FROM auto_cases GROUP BY day").fetchall())
    if OUT:
        OUT.write_text(json.dumps([dict(id=i, location=l, day=d, state=s, text=t) for i, l, d, s, t in cases], ensure_ascii=False, indent=1), encoding='utf-8')

asyncio.run(main())
