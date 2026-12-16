import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
LOC,AP=1350398,686055936
async def main():
    a=Altegio(location_id=LOC)
    ap=await a.get_appointment(AP); print('было:',ap.client_name,ap.services,ap.attendance)
    ids=[]
    for page in range(1,20):
        rows=(await a._request('GET',f'/locations/{LOC}/services',api_version=2,params={'page':page,'limit':100}))['data']
        ids+= [(int(r['id']),r['attributes']['title']) for r in rows if r['attributes']['title'].strip().lower() in ('комплекс 5','лэ комплекс 5')]
        if len(rows)<100: break
    print('каталог:',ids)
    if len(ids)!=1 or '--apply' not in sys.argv: return
    sid=ids[0][0]; svc=(await a._request('GET',f'/services/{LOC}/{sid}'))['data']; price=int(svc['price_min'])
    print('Комплекс 5 цена',price,svc['price_max'])
    st=Store('data/bot.sqlite3')
    after=await replace_single_service(a,ap,st,expected_id=ap.services[0]['id'],expected_price=ap.services[0]['price'],service_id=sid,price=price,
        approval='Report 11.12: bought Комплекс 5 x5, session 1 done today')
    print('стало:',after.services)
asyncio.run(main())
