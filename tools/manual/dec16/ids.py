import sqlite3,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from reviewed16 import C,OWNER
c=sqlite3.connect('data/bot.sqlite3')
ids=[r[0] for r in c.execute("select id from auto_cases where state='queued' and day='2026-12-16' and location not in (759379,960963,931882,862320) order by location,id")]
print(' '.join(str(i) for i in ids if i in C and i not in OWNER))
print('missing',[i for i in ids if i not in C or i in OWNER],file=sys.stderr)
