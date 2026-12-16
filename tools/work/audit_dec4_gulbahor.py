"""Independent GET-only audit of the first new purchase completed on Dec 4."""
import asyncio,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_closing import due,source_fingerprint
from visit_checkout import check_card
from financial_context import item_debt
async def main():
 c=sqlite3.connect(str(ROOT/'repo/data/bot.sqlite3'));c.row_factory=sqlite3.Row
 r=c.execute('SELECT * FROM auto_cases WHERE id=43').fetchone();assert r['state']=='done'
 p=json.loads(c.execute("SELECT body FROM plans WHERE json_extract(body,'$.appointment_id')=? AND json_extract(body,'$.location_id')=? ORDER BY rowid DESC LIMIT 1",(r['appointment'],r['location'])).fetchone()[0]);q=p['execution_quote'];offer=q['purchase']
 a=Altegio(r['location']);request=a._request
 async def readonly(method,*args,**kw):
  assert method=='GET';return await request(method,*args,**kw)
 a._request=readonly
 ap=await a.get_appointment(r['appointment']);raw=await a._raw_record(ap.id)
 assert ap.attendance==1 and source_fingerprint(raw)==q['source']
 sale=await a._sale(q['document']);assert due(sale)==offer['debt']==1562000
 assert sum(t['amount'] for t in sale['state']['payment_transactions'])==600000
 loyalty=await client_loyalty(a,ap.client_id)
 members=loyalty['abonements'];assert len(members)==1
 m=members[0];assert m.get('united_balance',m.get('united_balance_services_count'))==4
 tx=(await a._request('GET',f"/storage_operations/goods_transactions/{a.location_id}/{m['goods_transaction_id']}"))['data']
 assert tx['document_id']==q['document'] and tx['client_id']==ap.client_id
 assert item_debt(sale,m['goods_transaction_id'])[0]==1562000
 await check_card(a,ap,offer['certificate']['id'],0)
 number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='create_next')
 result=json.loads(c.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=?',(a.location_id,ap.id,number)).fetchone()[0])
 nr=await a._raw_record(result['next_appointment_id']);n=await a.get_appointment(result['next_appointment_id'])
 assert nr['attendance']==0 and nr['comment']=='ост 4/5 долг 1562000'
 assert n.client_id==ap.client_id and n.dt.isoformat()==q['next']['dt'] and n.team_member_id==q['next']['staff']
 audit={'id':43,'client':p['client'],'location':a.location_id,'received':600000,'balance':'4/5','debt':1562000,'next_appointment':n.id,'next_comment':nr['comment'],'verified':True}
 target=ROOT/'work/dec4_closed_audit.json';rows=json.loads(target.read_text(encoding='utf-8'));rows=[v for v in rows if v['id']!=43]+[audit];target.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
 print('VERIFIED_CASE_43_NEW_MEMBERSHIP_IN_CURRENT_VISIT',flush=True)
asyncio.run(main())
