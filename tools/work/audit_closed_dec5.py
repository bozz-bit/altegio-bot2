import asyncio,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_closing import due,source_fingerprint,verify_membership_redemption
from financial_context import item_debt
from visit_checkout import check_card
async def main():
 db=sqlite3.connect(str(ROOT/'repo/data/bot.sqlite3'));db.row_factory=sqlite3.Row
 checks=json.loads((ROOT/'work/dec5-preflight.json').read_text(encoding='utf-8'));keys=[r['id'] for r in checks if r['ready']]
 if len(sys.argv)>1:keys=[int(v) for v in sys.argv[1:]]
 out=[];sem=asyncio.Semaphore(3)
 async def audit(key):
  async with sem:
   case=db.execute('SELECT * FROM auto_cases WHERE id=?',(key,)).fetchone()
   if case['state']!='done':return
   loc,aid=case['location'],case['appointment'];assert db.execute('SELECT state FROM executions WHERE location=? AND appointment=?',(loc,aid)).fetchone()[0]=='done'
   p=json.loads(db.execute("SELECT body FROM plans WHERE json_extract(body,'$.appointment_id')=? AND json_extract(body,'$.location_id')=? ORDER BY rowid DESC LIMIT 1",(aid,loc)).fetchone()[0]);q=p['execution_quote'];a=Altegio(loc);request=a._request
   async def read(method,*args,**kw):
    assert method=='GET';return await request(method,*args,**kw)
   a._request=read;raw=await a._raw_record(aid);assert raw['attendance']==1 and source_fingerprint(raw)==q['source']
   sale=await a._sale(q['document']);offer=q.get('purchase') or q.get('topup');svc=q.get('service_advance');expected_debt=offer['debt'] if q.get('purchase') else 0;assert due(sale)==expected_debt
   receipts=(q.get('visit_checkout') or {}).get('payments')
   if receipts is None:receipts=[m for m in q['payments'] if m['kind']=='pay_account']
   accounts={}
   for m in receipts:accounts[m['method']['account_id']]=accounts.get(m['method']['account_id'],0)+m['amount']
   actual={}
   for t in sale['state']['payment_transactions']:actual[t['account_id']]=actual.get(t['account_id'],0)+t['amount']
   assert actual==accounts
   result1=db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=1',(loc,aid)).fetchone();first=json.loads(result1[0]) if result1 else {}
   balance='';mid=None;before=None;total=None
   if q.get('purchase'):
    mid=first['membership'];before=total=offer['total'];assert first['purchase_item'] in first['product_items'];assert item_debt(sale,first['purchase_item'])[0]==offer['debt']
    tx=(await a._request('GET',f'/storage_operations/goods_transactions/{loc}/{first["purchase_item"]}'))['data'];assert tx['document_id']==q['document'] and tx['client_id']==p['client_id'] and tx['cost']==offer['price'] and tx['create_date'].startswith('2026-12-05')
    card=offer['certificate']
    if card:await check_card(a,await a.get_appointment(aid),card['id'],card['before']-card['amount'])
   elif q.get('topup'):
    mid=offer['membership'];before,total=offer['before'],offer['total'];old=await a._sale(offer['document']);assert item_debt(old,offer['item'])[0]==offer['debt']
    number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='apply_visit_topup_certificates');applied=json.loads(db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=?',(loc,aid,number)).fetchone()[0]);assert sum(c['balance'] for c in applied['certificate_balances'])==offer.get('excess',0)
    for c in applied['certificate_balances']:await check_card(a,await a.get_appointment(aid),c['id'],c['balance'])
   else:
    member=[m for m in q['payments'] if m['kind']=='pay_membership']
    if member:mid=member[0]['method']['loyalty_abonement_id'];before,total=member[0]['before'],member[0]['total']
    for m in q['payments']:
     if m['method'].get('slug')=='loyalty_certificate':await check_card(a,await a.get_appointment(aid),m['method']['loyalty_certificate_id'],m['certificate_before']-m['amount'])
   if mid:
    loyalty=await client_loyalty(a,p['client_id']);found=[m for m in loyalty['abonements'] if m['id']==mid]
    if not found and before==1:found=[m for m in (await client_loyalty(a,p['client_id'],membership_statuses=['wasted']))['abonements'] if m['id']==mid]
    assert len(found)==1 and found[0].get('united_balance',found[0].get('united_balance_services_count'))==before-1
    balance=f'{before-1}/{total}';uses=[t for t in sale['state']['loyalty_transactions'] if t.get('loyalty_abonement_id')==mid];service=next(i for i in sale['state']['items'] if i.get('service_id'))
    assert verify_membership_redemption({'method':{'slug':'loyalty_abonement','loyalty_abonement_id':mid},'before':before,'total':total,'amount':q['due']},sale,uses,q['document'],service_item=service,expected_remaining=expected_debt)==balance
   if svc:
    loyalty=await client_loyalty(a,p['client_id']);assert not loyalty['abonements'];items=set(first['product_items']);cards=[c for c in loyalty['certificates'] if c.get('goods_transaction_id') in items];assert sum(c['balance'] for c in cards)==svc['advance']
   next_id=None;next_at=None
   for number,step in enumerate(p['steps'],1):
    if step['kind']!='create_next':continue
    result=json.loads(db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=?',(loc,aid,number)).fetchone()[0]);next_id=result['next_appointment_id'];nr=await a._raw_record(next_id);n=await a.get_appointment(next_id)
    assert n.client_id==p['client_id'] and n.attendance==0 and n.dt.isoformat()==q['next']['dt'] and n.team_member_id==q['next']['staff']
    assert nr['comment']==step['args']['comment_template'].replace('{balance}',balance).strip()
    assert sorted((s['id'],s['price']) for s in n.services)==sorted((s['id'],s['price']) for s in q['next']['services'])
    assert all('акци' not in s['name'].lower() for s in n.services);next_at=n.dt.isoformat()
   row={'id':key,'location':loc,'appointment':aid,'client':p['client'],'received':sum(actual.values()),'balance':balance,'debt':offer['debt'] if offer else None,'next_appointment':next_id,'next_at':next_at,'verified':True};out.append(row);print('VERIFIED',key,p['client'],row['received'],balance,flush=True)
 await asyncio.gather(*(audit(k) for k in keys));target=ROOT/'work/dec5-closed-audit.json';old=json.loads(target.read_text(encoding='utf-8')) if target.exists() else [];ids={v['id'] for v in out};target.write_text(json.dumps([v for v in old if v['id'] not in ids]+out,ensure_ascii=False,indent=2),encoding='utf-8');print('VERIFIED_TOTAL',len(out),flush=True)
asyncio.run(main())
