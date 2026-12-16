# Wrap Altegio._request to print the failing path, then run brrun14 for the given messages.
import sys,runpy
sys.path.insert(0,'.')
import altegio
orig=altegio.Altegio._request
async def wrapped(self,method,path,*a,**k):
    try: return await orig(self,method,path,*a,**k)
    except Exception as e:
        print('FAILED',method,path,str(e)[:80],flush=True); raise
altegio.Altegio._request=wrapped
sys.argv=['brrun14.py']+sys.argv[1:]
runpy.run_path('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/brrun14.py',run_name='__main__')
