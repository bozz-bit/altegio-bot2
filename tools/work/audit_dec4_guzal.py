import asyncio,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_closing import due,source_fingerprint,verify_membership_redemption
from financial_context import item_debt
async def main():
 db=sqlite3.connect(str(ROOT/'repo/data/bot.sqlite3'))
 p=json.loads(db.execute("SELECT body FROM plans WHERE json_extract(body,'$.appointment_id')=686683419 ORDER BY rowid DESC LIMIT 1").fetchone()[0]);q=p['execution_quote']
 assert db.execute('SELECT state FROM executions WHERE location=1364297 AND appointment=686683419').fetchone()==('done',)
 a=Altegio(1364297);request=a._request
 async def readonly(method,*args,**kw):
  assert method=='GET';return await request(method,*args,**kw)
 a._request=readonly
 raw=await a._raw_record(686683419);assert raw['attendance']==1 and source_fingerprint(raw)==q['source']
 sale=await a._sale(q['document']);assert due(sale)==0
 txs=sale['state']['payment_transactions'];assert sum(t['amount'] for t in txs)==4780000
 assert {t['account_id'] for t in txs}=={q['visit_checkout']['payments'][0]['method']['account_id']}
 issued=json.loads(db.execute('SELECT body FROM execution_results WHERE location=1364297 AND appointment=686683419 AND step=1').fetchone()[0]);mid=issued['membership']
 loyalty=await client_loyalty(a,p['client_id']);member=next(m for m in loyalty['abonements'] if m['id']==mid)
 assert member.get('united_balance',member.get('united_balance_services_count'))==5
 assert member['type']['united_balance_services_count']==5
 item=member['goods_transaction_id'];assert item==issued['purchase_item']
 assert item_debt(sale,item)[0]==0
 good=next(i for i in sale['state']['items'] if i['id']==item);assert good['cost_to_pay_total']==4780000
 purchase=(await a._request('GET',f'/storage_operations/goods_transactions/{a.location_id}/{item}'))['data']
 assert purchase['document_id']==q['document'] and purchase['client_id']==p['client_id'] and purchase['cost']==4780000 and purchase['create_date'].startswith('2026-12-04')
 assert {c['id']:c['balance'] for c in loyalty['certificates']}=={3400473:300000,3322079:165000}
 uses=[t for t in sale['state']['loyalty_transactions'] if t.get('loyalty_abonement_id')==mid]
 service=next(i for i in sale['state']['items'] if i.get('service_id'))
 assert verify_membership_redemption({'method':{'slug':'loyalty_abonement','loyalty_abonement_id':mid},'before':6,'total':6,'amount':1085000},sale,uses,q['document'],service_item=service,expected_remaining=0)=='5/6'
 number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='create_next')
 result=json.loads(db.execute('SELECT body FROM execution_results WHERE location=1364297 AND appointment=686683419 AND step=?',(number,)).fetchone()[0])
 nr=await a._raw_record(result['next_appointment_id']);n=await a.get_appointment(result['next_appointment_id'])
 assert nr['attendance']==0 and nr['comment']=='ост 5/6'
 assert n.client_id==p['client_id'] and n.dt.isoformat()==q['next']['dt'] and n.team_member_id==q['next']['staff']
 kind=(await a._request('GET',f"/chains/{q['purchase']['chain']}/loyalty/membership_types/467400"))['data'];assert kind['cost']==4774000 and kind['united_balance_services_count']==5
 audit={'id':105,'client':p['client'],'location':a.location_id,'received':4780000,'balance':'5/6','debt':0,'next_appointment':n.id,'next_comment':nr['comment'],'verified':True}
 target=ROOT/'work/dec4_closed_audit.json';rows=json.loads(target.read_text(encoding='utf-8'));rows=[r for r in rows if r['id']!=105]+[audit];target.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
 print('VERIFIED',json.dumps(audit,ensure_ascii=False))
asyncio.run(main())
