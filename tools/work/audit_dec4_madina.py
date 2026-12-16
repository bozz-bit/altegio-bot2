import asyncio,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_closing import due,source_fingerprint
async def main():
 db=sqlite3.connect(str(ROOT/'repo/data/bot.sqlite3'))
 assert db.execute('SELECT state FROM executions WHERE location=1339453 AND appointment=686663492').fetchone()==('done',)
 p=json.loads(db.execute("SELECT body FROM plans WHERE json_extract(body,'$.appointment_id')=686663492 ORDER BY rowid DESC LIMIT 1").fetchone()[0]);q=p['execution_quote'];a=Altegio(1339453);request=a._request
 async def readonly(method,*args,**kw):
  assert method=='GET';return await request(method,*args,**kw)
 a._request=readonly
 raw=await a._raw_record(686663492);assert raw['attendance']==1 and source_fingerprint(raw)==q['source']
 sale=await a._sale(q['document']);assert due(sale)==0 and not sale['state']['loyalty_transactions']
 services=[i for i in sale['state']['items'] if i.get('service_id')];goods=[i for i in sale['state']['items'] if i.get('good_id')]
 assert len(services)==len(goods)==1 and services[0]['cost_to_pay_total']==200000 and goods[0]['cost_to_pay_total']==100000
 paid=sale['state']['payment_transactions'];assert sum(t['amount'] for t in paid)==300000
 assert {t['account_id'] for t in paid}=={q['visit_checkout']['payments'][0]['method']['account_id']} and q['visit_checkout']['payments'][0]['cash'] is True
 assert sum(t['amount'] for t in paid if t['sale_item_id']==services[0]['id'])==200000
 assert sum(t['amount'] for t in paid if t['sale_item_id']==goods[0]['id'])==100000
 loyalty=await client_loyalty(a,p['client_id']);assert not loyalty['abonements'] and len(loyalty['certificates'])==1
 card=loyalty['certificates'][0];assert card['balance']==100000 and card['goods_transaction_id']==goods[0]['id']
 tx=(await a._request('GET',f'/storage_operations/goods_transactions/{a.location_id}/{goods[0]["id"]}'))['data'];assert tx['document_id']==q['document'] and tx['client_id']==p['client_id'] and tx['cost']==100000 and tx['create_date'].startswith('2026-12-04')
 number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='create_next')
 r=json.loads(db.execute('SELECT body FROM execution_results WHERE location=1339453 AND appointment=686663492 AND step=?',(number,)).fetchone()[0]);nr=await a._raw_record(r['next_appointment_id']);n=await a.get_appointment(r['next_appointment_id'])
 assert nr['attendance']==0 and nr['comment']=='пред 100000' and n.client_id==p['client_id'] and n.dt.isoformat()==q['next']['dt'] and n.team_member_id==q['next']['staff']
 assert len(n.services)==1 and n.services[0]['name']=='Комплекс 1' and 'акци' not in n.services[0]['name'].lower()
 audit={'id':123,'client':p['client'],'location':a.location_id,'received':300000,'service_paid':200000,'certificate':card['id'],'prepayment':100000,'next_appointment':n.id,'next_datetime':n.dt.isoformat(),'next_service':n.services[0]['name'],'next_comment':nr['comment'],'verified':True}
 target=ROOT/'work/dec4_closed_audit.json';rows=json.loads(target.read_text(encoding='utf-8'));rows=[v for v in rows if v['id']!=123]+[audit];target.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
 print('VERIFIED',json.dumps(audit,ensure_ascii=False))
asyncio.run(main())
