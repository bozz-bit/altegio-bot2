import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    c=sqlite3.connect('data/bot.sqlite3')
    loc=c.execute('select location from auto_cases where id=?',(int(sys.argv[1]),)).fetchone()[0]
    a=Altegio(location_id=loc)
    svcs=await a._request('GET',f'/company/{loc}/services')
    for s in (svcs if isinstance(svcs,list) else svcs.get('data',[])):
        if 'омплекс 1' in s.get('title',''):
            m=await a._request('GET',f'/locations/{loc}/services/{s["id"]}',api_version=2,params=[('include[]','resources'),('include[]','company_links')])
            res=m['data'].get('relationships',{}).get('resources',{}).get('data')
            comp=[x.get('attributes',{}).get('composite_service_id') for x in m.get('included',[]) if x.get('attributes',{}).get('composite_service_id')]
            print(loc,s['id'],s['title'],'resources=',res,'composite=',comp)
asyncio.run(main())
