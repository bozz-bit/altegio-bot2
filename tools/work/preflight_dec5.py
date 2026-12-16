import asyncio,json,sys
from pathlib import Path
from datetime import date
from dataclasses import asdict
ROOT=Path.cwd().parent;sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from rules import build_plan
from executor import prepare_plan
from visit_flow import match_report,bind_report
from price_book import identity
from membership_intent import resolve_membership_intent
rows=json.loads((ROOT/'work/dec5-reviewed-extractions.json').read_text(encoding='utf-8'));out=[];sem=asyncio.Semaphore(3)
async def preflight(r):
 async with sem:
  a=Altegio(r['location']);request=a._request
  async def readonly(method,*args,**kw):
   assert method=='GET','Preflight must not mutate Altegio';return await request(method,*args,**kw)
  a._request=readonly
  v={'id':r['id'],'location':r['location']}
  try:
   p=r['parsed'];ap=await match_report(p,a,date(2026,12,5));assert ap
   p=bind_report(p,ap);p=await resolve_membership_intent(p,ap,a)
   plan=build_plan(p,date(2026,12,5),r['location'],skip_next=ap.client_id==0);plan.appointment_id,plan.client_id=ap.id,ap.client_id
   if plan.questions:raise ValueError('; '.join(plan.questions))
   summary=await prepare_plan(plan,a)
   for payment in plan.execution_quote.get('payments',[]):
    if payment['kind']!='pay_membership' or plan.membership_purchase:continue
    assert p['membership_total_visits'] in (payment['total'],payment.get('nominal_total',payment['total']))
    if p.get('membership_session') is not None:assert p['membership_session']==payment['total']-payment['before']+1,'Номер сеанса отличается от остатка Altegio'
    if identity(p.get('membership_type_name')):assert identity(p['membership_type_name'])==identity(payment.get('type_title'))
   top=plan.execution_quote.get('topup')
   if top and p.get('debt') is not None:assert abs(top['debt']-p['debt'])<10000,'Долг отличается от отчёта более чем на 10000'
   v.update(ready=True,client=plan.client,appointment=ap.id,summary=summary,plan=asdict(plan))
   print('READY',r['id'],plan.client,ap.id,flush=True)
  except Exception as e:v.update(ready=False,error=str(e) or type(e).__name__);print('HOLD',r['id'],str(e) or type(e).__name__,flush=True)
  out.append(v)
async def main():
 await asyncio.gather(*(preflight(r) for r in rows));(ROOT/'work/dec5-preflight.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=lambda x:x.isoformat()),encoding='utf-8');print('READY_TOTAL',sum(r['ready'] for r in out),flush=True)
asyncio.run(main())
