import asyncio,sys
sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
sys.path.insert(0,'.')
import mknext2
from altegio import Altegio
sys.argv=['x','go','3150960']
async def main():
    await mknext2.put(1188295,685965917,'Комплекс 1','2027-01-09T10:00:00','пред 330000 на аб 1/5 2662000',True)
    await mknext2.put(1188295,682871046,'Комплекс 2','2027-01-14T18:30:00','ост 3/7 и 3/5',True)
    a=Altegio(location_id=1188295); src=await a._raw_record(682871046)
    k1=[s for s in src['services'] if s['title']=='Комплекс 1'][0]
    nx=[z for z in await a.list_appointments(__import__('datetime').date(2027,1,14)) if z.client_id==src['client']['id']]
    assert len(nx)==1; r=await a._raw_record(nx[0].id)
    sv=[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']]
    if all(x['id']!=k1['id'] for x in sv): sv.append({'id':k1['id'],'cost':k1['cost'],'first_cost':k1['first_cost'],'discount':0})
    body={'staff_id':r['staff_id'],'services':sv,'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length']+src['seance_length']//2 if len(sv)>len(r['services']) else r['seance_length'],
          'comment':r.get('comment') or '','attendance':0,'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/1188295/{r["id"]}',json=body)
    v=await a._raw_record(r['id']); print('Мавлюда next',v['id'],v['datetime'],[x['title'] for x in v['services']],v['seance_length'])
asyncio.run(main())
