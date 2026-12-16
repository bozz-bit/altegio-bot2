# abpay.py LOC RID ABID [ACC AMOUNT] [go]: redeem one membership session in the visit, mark «пришла»,
# then pay AMOUNT from account ACC into that membership's purchase debt.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import financial_context
args=[x for x in sys.argv[1:] if x!='go']; go='go' in sys.argv
LOC,RID,ABID=map(int,args[:3]); ACC,AMT=(map(int,args[3:5]) if len(args)>=5 else (None,0))
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    fin=await financial_context(a,raw,ABID,None,None); print('debt before',fin['debt'],'att',raw['attendance'])
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable') and m['loyalty_abonement_id']==ABID]
    print('pays',s['state']['payment_transactions'],'loy',len(s['state']['loyalty_transactions']),'ab option',len(ab))
    if ACC:
        accs=[m for m in s['payment_methods'] if m.get('slug')=='account']; print('accounts',[(m['account']['id'],m['account']['title'],m['account']['is_cash']) for m in accs])
    if not go: return
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and len(ab)==1
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    except Exception as e: print('PUT att ERR',repr(e)[:200])
    if ACC:
        await a._request('POST',f"/locations/{LOC}/sale/{fin['purchase_document']}/payment",json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':AMT}})
    raw=await a._raw_record(RID); fin=await financial_context(a,raw,ABID,None,None); l=await client_loyalty(a,r['client']['id'])
    print('att',raw['attendance'],'debt after',fin['debt'],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']])
asyncio.run(main())
