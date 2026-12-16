import asyncio,json,sqlite3,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from datetime import date
from collections import Counter
from dotenv import load_dotenv
load_dotenv('.env')
from altegio import Altegio,AltegioError
from auto_closing import AutoQueue
from report_watch import ReportInbox
from locations import short_title
async def main():
 db=sqlite3.connect('file:data/bot.sqlite3?mode=ro',uri=True);q=object.__new__(AutoQueue);q.db=db;q.inbox=object.__new__(ReportInbox);q.inbox.db=db
 ids=[r[0] for r in db.execute('SELECT DISTINCT location FROM watch_scope WHERE NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=watch_scope.owner AND i.location=watch_scope.location)')]
 cases=[q.case(k) for k, in db.execute("SELECT id FROM auto_cases WHERE day='2026-12-04'")];cases=[c for c in cases if q.active_scope(c)]
 sem=asyncio.Semaphore(3);out=[]
 async def inspect(loc):
  async with sem:
   a=Altegio(loc);row={'location':loc,'branch':short_title(loc)}
   try:
    masters,appts=await asyncio.gather(a.working_masters(date(2026,12,4)),a.list_appointments(date(2026,12,4)))
    live=[r for r in appts if not r.deleted];relevant=[r for r in live if not masters or r.team_member_id in masters]
    local=[c for c in cases if c['location']==loc];states=dict(Counter(c['state'] for c in local))
    row.update(states=states,total_appointments=len(live),relevant=len(relevant),statuses=dict(Counter(str(r.attendance) for r in relevant)),confirmed_remaining=sum(r.attendance==2 for r in relevant),pending_cases=[c['id'] for c in local if c['state']!='done'])
    row['all_reports_done']=bool(local) and not row['pending_cases']
    row['fully_closed']=row['all_reports_done'] and row['confirmed_remaining']==0
   except Exception as e:row['error']=str(e) if isinstance(e,AltegioError) else type(e).__name__
   out.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
 await asyncio.gather(*(inspect(loc) for loc in ids))
 Path('../work/dec4-branch-completion-live.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
asyncio.run(main())
