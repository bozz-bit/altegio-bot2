# Owner 13.12 «сразу ставь не пришел на визиты которые нету отчета»: master-column visits of 13.12 without a report, branch closed.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
P=[(1302760,[683163084,687237925,686925005,685819472,683163580,688231041,682646156,686319293,686806469]),
(1304220,[686813230,686334735,679630070,680601060]),
(1309806,[684729741,686465853,686059657]),
(1323705,[688254784,682484966,686076709,686076783,687944981]),
(1328749,[687499890]),
(1339453,[686003688,682890421,683212642,688275662,687305525]),
(1345570,[686879644]),(1350398,[687312206,684503199]),(1350399,[682296559]),
(1350406,[688031395,680869377]),(1357306,[687935123]),(1357307,[683663398,688031476])]
async def main():
    n=0
    for loc,ids in P:
        a=Altegio(location_id=loc)
        for rid in ids:
            r=await a._raw_record(rid)
            if r['attendance'] not in (0,2) or r['datetime'][:10]!='2026-12-13': print('skip',rid,r['attendance']); continue
            body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
                  'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':-1,
                  'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
            await a._request('PUT',f'/record/{loc}/{rid}',json=body); n+=1
            print(loc,rid,r['client']['name'],r['attendance'],'->',(await a._raw_record(rid))['attendance'])
    print('marked',n)
asyncio.run(main())
