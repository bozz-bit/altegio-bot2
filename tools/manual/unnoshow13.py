# Амира Темура sent 13.12 reports at 23:52-00:10: undo my no-show for reported visits (back to «подтвердил»).
# Owner 13.12 «сразу ставь не пришел на визиты которые нету отчета»: master-column visits of 13.12 without a report, branch closed.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
P=[(1313023,[687288680,687561777,684072181,684943907,688123112,687791088])]
async def main():
    n=0
    for loc,ids in P:
        a=Altegio(location_id=loc)
        for rid in ids:
            r=await a._raw_record(rid)
            if r['attendance']!=-1 or r['datetime'][:10]!='2026-12-13': print('skip',rid,r['attendance']); continue
            body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
                  'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':2,
                  'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
            await a._request('PUT',f'/record/{loc}/{rid}',json=body); n+=1
            print(loc,rid,r['client']['name'],r['attendance'],'->',(await a._raw_record(rid))['attendance'])
    print('marked',n)
asyncio.run(main())
