import asyncio,json,os,sys
from pathlib import Path
from datetime import date
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from aiogram import Bot
from storage import Store
from auto_closing import AutoCloser
from executor import prepare_plan
from learning import memory_context
async def no_ai(*a,**kw):raise RuntimeError('NO_OPENAI_API_IN_REVIEWED_DEC5_BATCH')
async def guarded_prepare(plan,alt):
 summary=await prepare_plan(plan,alt)
 top=(plan.execution_quote or {}).get('topup')
 if top and plan.reported_debt is not None and abs(top['debt']-plan.reported_debt)>=10000:
  raise ValueError('Долг отличается от отчёта больше чем на 10000; нужны данные владельца')
 return summary
async def main():
 store=Store(str(ROOT/'repo/data/bot.sqlite3'))
 assert not store.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone()
 owner=int(os.getenv('TELEGRAM_REPORT_OWNER_ID') or os.environ['ALLOWED_USER_IDS'].split(',')[0])
 reviewed={r['id']:r for r in json.loads((ROOT/'work/dec5-reviewed-extractions.json').read_text(encoding='utf-8'))}
 checks=json.loads((ROOT/'work/dec5-preflight.json').read_text(encoding='utf-8'))
 ready=[r['id'] for r in checks if r['ready']];progress=json.loads((ROOT/'work/dec5-execution-progress.json').read_text(encoding='utf-8')) if (ROOT/'work/dec5-execution-progress.json').exists() else []
 async with Bot(os.environ['TELEGRAM_BOT_TOKEN']) as bot:
  engine=AutoCloser(store,bot,{owner},ZoneInfo('Asia/Qyzylorda'),parser=no_ai,preparer=guarded_prepare)
  for key in sorted(ready):
   c=engine.queue.case(key)
   if c['state']=='done':continue
   assert c['owner']==owner and c['day']=='2026-12-05' and engine.queue.active_scope(c) and engine.queue.days.allowed(c)
   if c['appointment'] and engine.queue.journal(c['location'],c['appointment']):
    print('STOP_EXISTING_JOURNAL',key,flush=True);break
   assert c['state']=='queued'
   history=json.loads(c['history']);mem=memory_context(store,owner,c['location'],c['next_text'],history,relevant_only=True)
   engine.cached_parser.remember_reviewed(c['next_text'],reviewed[key]['parsed'],owner=owner,location=c['location'],history=history,memories=mem,reviewer='Codex: reviewed in owner chat; approved Dec5 batch; live GET preflight passed')
   engine.queue.update(key,retry_after=0)
   print('START',key,reviewed[key]['parsed']['client'],flush=True)
   await engine.process(engine.queue.case(key));r=engine.queue.case(key)
   entry={'id':key,'state':r['state'],'appointment':r['appointment'],'result':r['result'] or r['question']};progress.append(entry)
   (ROOT/'work/dec5-execution-progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
   print('RESULT',key,r['state'],r['result'] or r['question'],flush=True)
   if r['appointment'] and engine.queue.journal(r['location'],r['appointment'])=='needs_review':
    print('STOP_UNCERTAIN_WRITE',key,flush=True);break
 store.close()
if __name__=='__main__':asyncio.run(main())
