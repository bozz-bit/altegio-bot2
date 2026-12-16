"""Run manually reviewed parses through the bot's own closing engine (no AI).
python run_reviewed.py validate | dismiss | run ID [ID ...] | all"""
import asyncio, json, os, sys
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, os.getcwd()); sys.path.insert(0, str(Path(__file__).parent))
from dotenv import load_dotenv
load_dotenv(Path(os.getcwd()) / '.env')
from reviewed16 import C, DISMISS, OWNER
PIN={67:688140162,69:684448901,16:688814652}
import auto_closing
CUR={}
async def _pick(parsed,alt,today): return await alt.get_appointment(CUR['ap'])
auto_closing.match_report=_pick
from parser_wire import expand_report

mode, args = sys.argv[1], [int(x) for x in sys.argv[2:]]
TZ = ZoneInfo(os.getenv('BUSINESS_TIMEZONE', 'Asia/Qyzylorda'))
REVIEWER = 'claude-manual-2026-12-16'

if mode == 'validate':
    bad = 0
    for k, v in C.items():
        try:
            r = expand_report(v)
            print(k, 'OK', 'questions:', len(r['questions']))
        except Exception as e:
            bad += 1; print(k, 'BAD', repr(e)[:300])
    print('total', len(C), 'bad', bad, '| dismiss', DISMISS, '| owner', list(OWNER))
    sys.exit()

from aiogram import Bot
from storage import Store
from auto_closing import AutoCloser
from learning import memory_context

async def no_ai(*a, **kw):
    raise RuntimeError('NO_AI_MANUAL_REVIEW')

async def main():
    store = Store(os.getenv('BOT_DB_PATH', 'data/bot.sqlite3'))
    if mode == 'dismiss':
        with store.db:
            for k in DISMISS:
                store.db.execute("UPDATE auto_cases SET state='archived' WHERE id=? AND state='queued'", (k,))
        print('archived', DISMISS); return
    assert not store.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone(), 'unfinished execution'
    allowed = [int(x) for x in os.environ['ALLOWED_USER_IDS'].split(',') if x.strip()]
    owner = int(os.getenv('TELEGRAM_REPORT_OWNER_ID') or allowed[0])
    ids = list(C) if mode == 'all' else args
    async with Bot(os.environ['TELEGRAM_BOT_TOKEN']) as bot:
        engine = AutoCloser(store, bot, {owner}, TZ, parser=no_ai)
        for key in ids:
            c = engine.queue.case(key)
            if not c or c['state'] != 'queued':
                print('SKIP', key, c and c['state'], flush=True); continue
            if c['appointment'] and engine.queue.journal(c['location'], c['appointment']):
                print('STOP_EXISTING_JOURNAL', key, flush=True); break
            history = json.loads(c['history'])
            mem = memory_context(store, owner, c['location'], c['next_text'], history, relevant_only=True)
            engine.cached_parser.remember_reviewed(c['next_text'], expand_report(C[key]), owner=owner, location=c['location'],
                                                   reviewer=REVIEWER, history=history, memories=mem)
            engine.queue.update(key, retry_after=0); CUR['ap']=PIN[key]
            try:
                await engine.process(engine.queue.case(key))
            except Exception as e:
                print('EXC', key, repr(e)[:300], flush=True)
            r = engine.queue.case(key)
            print(f"== {key} {C[key]['name']} | {r['state']} | appt {r['appointment']}", flush=True)
            if r['question']: print('   Q:', r['question'][:400].replace('\n', ' / '), flush=True)
            if r['result']: print('   R:', r['result'][:500].replace('\n', ' / '), flush=True)
            if r['appointment'] and engine.queue.journal(r['location'], r['appointment']) == 'needs_review':
                print('STOP_UNCERTAIN_WRITE', key, flush=True); break
    store.db.close()

asyncio.run(main())
