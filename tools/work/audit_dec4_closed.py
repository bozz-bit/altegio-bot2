"""Independent GET-only verification of completed Dec 4 executions."""
import asyncio,json,os,sys
from pathlib import Path
from datetime import date
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from storage import Store
from auto_closing import AutoQueue
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import item_debt
from visit_closing import due,source_fingerprint,verify_membership_redemption
from visit_checkout import check_card

async def main():
    store=Store(str(ROOT/'repo/data/bot.sqlite3'));q=AutoQueue(store.db);out=[];sem=asyncio.Semaphore(3)
    keys=[r[0] for r in store.db.execute("SELECT id FROM auto_cases WHERE day='2026-12-04' AND state='done'").fetchall()]
    if len(sys.argv)>1: keys=[k for k in keys if k in {int(v) for v in sys.argv[1:]}]
    async def audit(key):
        async with sem:
            c=q.case(key);loc,aid=c['location'],c['appointment'];assert q.journal(loc,aid)=='done'
            p=json.loads(store.db.execute("SELECT body FROM plans WHERE json_extract(body,'$.appointment_id')=? AND json_extract(body,'$.location_id')=? ORDER BY rowid DESC LIMIT 1",(aid,loc)).fetchone()[0])
            quote=p['execution_quote'];alt=Altegio(loc);request=alt._request
            async def readonly(method,*a,**kw):
                assert method=='GET';return await request(method,*a,**kw)
            alt._request=readonly
            raw=await alt._raw_record(aid);assert raw['attendance']==1
            assert source_fingerprint(raw,guest=p['client_id']==0)==quote['source']
            sale=await alt._sale(quote['document']);assert due(sale)==0
            got=sum(t['amount'] for t in sale['state']['payment_transactions'])
            spec=p.get('membership_topup') or p.get('membership_purchase') or p.get('membership_advance')
            expected=sum(t['amount'] for t in spec['payments']) if spec else sum(t['amount'] for t in quote['payments'] if t['kind']=='pay_account')
            assert got==expected,(key,'cash receipt',got,expected)
            requests=(quote.get('visit_checkout') or {}).get('payments') or [m for m in quote['payments'] if m['kind']=='pay_account']
            expected_accounts={}
            actual_accounts={}
            for m in requests:
                account=m['method']['account_id'];expected_accounts[account]=expected_accounts.get(account,0)+m['amount']
            for m in sale['state']['payment_transactions']:
                account=m['account_id'];actual_accounts[account]=actual_accounts.get(account,0)+m['amount']
            assert expected_accounts==actual_accounts
            certificate_payments=[m for m in quote['payments'] if m['method'].get('slug')=='loyalty_certificate']
            if certificate_payments:
                appt=await alt.get_appointment(aid)
                for payment in certificate_payments:
                    await check_card(alt,appt,payment['method']['loyalty_certificate_id'],payment['certificate_before']-payment['amount'])
            top=quote.get('topup') or quote.get('advance');member=None;expected_balance=None
            if top:
                member=top['membership'];expected_balance=top['before']-1
                old=await alt._sale(top['document']);assert item_debt(old,top['item'])[0]==top['debt']
                appt=await alt.get_appointment(aid)
                if quote.get('advance'):
                    items=json.loads(store.db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=1',(loc,aid)).fetchone()[0])['product_items']
                    issued=(await client_loyalty(alt,p['client_id']))['certificates']
                    cards=[c for c in issued if c.get('goods_transaction_id') in items]
                    assert len(cards)==len(items) and sum(c['balance'] for c in cards)==top['advance']
                else:
                    number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='apply_visit_topup_certificates')
                    posted=json.loads(store.db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=?',(loc,aid,number)).fetchone()[0])
                    cards=posted['certificate_balances'];assert sum(c['balance'] for c in cards)==top.get('excess',0)
                for card in cards:await check_card(alt,appt,card['id'],card['balance'])
                balance=f"{expected_balance}/{top['total']}"
            else:
                methods=[m for m in quote['payments'] if m['kind']=='pay_membership']
                balance=''
                if methods:
                    assert len(methods)==1
                    m=methods[0];member=m['method']['loyalty_abonement_id'];expected_balance=m['before']-1
                    balance=f"{expected_balance}/{m['total']}"
            if member:
                rows=(await client_loyalty(alt,p['client_id']))['abonements']
                found=[m for m in rows if m['id']==member]
                if not found and expected_balance==0 and quote.get('advance'):
                    service=next(i for i in sale['state']['items'] if i.get('service_id'))
                    verify_membership_redemption(quote['payments'][0],sale,sale['state']['loyalty_transactions'],quote['document'],service_item=service,expected_remaining=0)
                else:
                    assert len(found)==1
                    assert found[0].get('united_balance',found[0].get('united_balance_services_count'))==expected_balance
            next_steps=[s for s in p['steps'] if s['kind']=='create_next'];next_id=None;comment=None
            if next_steps:
                number=next(i for i,s in enumerate(p['steps'],1) if s['kind']=='create_next')
                r=json.loads(store.db.execute('SELECT body FROM execution_results WHERE location=? AND appointment=? AND step=?',(loc,aid,number)).fetchone()[0]);next_id=r['next_appointment_id']
                nr=await alt._raw_record(next_id);next_quote=quote['next']
                assert nr['attendance']==0
                comment=next_steps[0]['args']['comment_template'].replace('{balance}',balance).strip()
                assert nr['comment']==comment
                actual=await alt.get_appointment(next_id)
                expected_staff,expected_dt=next_quote['staff'],next_quote['dt']
                if store.db.execute("SELECT 1 FROM sqlite_master WHERE name='appointment_corrections'").fetchone():
                    correction=store.db.execute('SELECT body FROM appointment_corrections WHERE appointment=?',(next_id,)).fetchone()
                    if correction:
                        correction=json.loads(correction[0]);assert correction['state']=='verified' and correction['current_appointment']==aid
                        expected_staff,expected_dt=correction['new_staff'],correction['new_datetime']
                assert actual.client_id==p['client_id'] and actual.team_member_id==expected_staff
                assert actual.dt.isoformat()==expected_dt
            row={'id':key,'client':p['client'],'location':loc,'received':got,'balance':balance,
                 'debt':top['debt'] if top else None,'next_appointment':next_id,'next_comment':comment,'verified':True}
            out.append(row);print('VERIFIED',key,p['client'],got,balance,comment,flush=True)
    await asyncio.gather(*(audit(k) for k in keys))
    target=ROOT/'work/dec4_closed_audit.json'
    previous=json.loads(target.read_text(encoding='utf-8')) if target.exists() else []
    combined={r['id']:r for r in previous}
    combined.update({r['id']:r for r in out})
    target.write_text(json.dumps(list(combined.values()),ensure_ascii=False),encoding='utf-8')
    print('VERIFIED_TOTAL',len(out),flush=True);store.close()
if __name__=='__main__':asyncio.run(main())
