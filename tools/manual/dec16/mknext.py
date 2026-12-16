# Manual next record (owner-approved): mknext.py LOC SOURCE_APPT YYYY-MM-DDTHH:MM STAFF SERVICE_ID COST LEN COMMENT [attend]
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
L,SRC,DT,STAFF,SVC,COST,LEN,COMMENT=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3]+':00+05:00',int(sys.argv[4]),int(sys.argv[5]),int(sys.argv[6]),int(sys.argv[7]),sys.argv[8]
async def main():
    a=Altegio(location_id=L); r=await a._raw_record(SRC); cid=r['client']['id']
    if 'attend' in sys.argv[9:] and r['attendance']!=1:
        await a._request('POST',f'/locations/{L}/appointments/{SRC}/attendance',json={'attendance':1})
        print('attendance ->',(await a._raw_record(SRC))['attendance'])
    ex=[x for x in (await a._request('GET',f'/records/{L}',params={'client_id':cid,'start_date':'2026-12-17','end_date':'2027-06-01','count':50}))['data'] if x['attendance']!=-1]
    if ex: print('EXISTING',[(x['id'],x['datetime']) for x in ex]); return
    body={'staff_id':STAFF,'services':[{'id':SVC,'cost':COST,'first_cost':COST,'discount':0}] if SVC else [],'client':{'id':cid},'datetime':DT,'seance_length':LEN,
          'comment':COMMENT,'attendance':0,'save_if_busy':'busy' in sys.argv[9:],'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0,'api_id':f'lalaser-next-{L}-{SRC}'}
    res=(await a._request('POST',f'/locations/{L}/appointments',json=body))['data']
    res=res[0] if isinstance(res,list) else res
    x=await a._raw_record(res['id'])
    print('created',x['id'],x['datetime'],x['staff_id'],[s['title'] for s in x['services']],repr(x.get('comment')),x['attendance'])
asyncio.run(main())
