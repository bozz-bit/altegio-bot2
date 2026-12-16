"""Continue one queued reviewed Dec 4 case, with fresh normal checks and no AI API."""
import asyncio,os,sys
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from aiogram import Bot
from storage import Store
from auto_closing import AutoCloser
async def no_ai(*a,**kw):raise RuntimeError('NO_AI_API_ALLOWED_IN_REVIEWED_BATCH')
async def main(key):
    store=Store(str(ROOT/'repo/data/bot.sqlite3'))
    assert not store.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone()
    owner=int(os.getenv('TELEGRAM_REPORT_OWNER_ID','0') or '0') or int(os.environ['ALLOWED_USER_IDS'].split(',')[0])
    async with Bot(os.environ['TELEGRAM_BOT_TOKEN']) as bot:
        engine=AutoCloser(store,bot,{owner},ZoneInfo('Asia/Qyzylorda'),parser=no_ai)
        case=engine.queue.case(key)
        assert case['owner']==owner and case['day']=='2026-12-04' and case['state']=='queued'
        assert not case['appointment'] or engine.queue.journal(case['location'],case['appointment']) is None
        assert engine.queue.days.allowed(case) and engine.enabled(owner)
        await engine.process(case)
        result=engine.queue.case(key);print('RESULT',key,result['state'],result.get('question') or result.get('result'),flush=True)
        await engine.notify()
    store.close()
if __name__=='__main__':asyncio.run(main(int(sys.argv[1])))
