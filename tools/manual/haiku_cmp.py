import sys,json;sys.path.insert(0,'.')
DIR='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
src=open(DIR+'review.py',encoding='utf-8').read()
exec(src.split('\nC={')[0])
P=['promo']; A=['ab']; T=['ab','topup']; NEW=['ab','new']
from parser_wire import expand_report
gold=json.load(open(DIR+'haiku_gold.json',encoding='utf-8')); out=json.load(open(DIR+'haiku_out.json',encoding='utf-8'))
F=['client','time','promo','membership_visit','membership_topup','membership_purchase','main_services','payments','pledge','pledge_method','deposit_used','total','debt','membership_type_name','membership_total_visits','membership_price','certificate_used','next_visit','next_service']
ok=0;fails={}
for g in gold:
    want=expand_report(eval(g['gold'])); got=out.get(str(g['id']))
    try: got=expand_report(got)
    except Exception as e: print(g['id'],'INVALID',str(e)[:150]); fails['invalid']=fails.get('invalid',0)+1; continue
    diff=[]
    for k in F:
        if k not in want: continue
        a,b=want.get(k),got.get(k)
        if k=='client': a,b=(a or '').split()[0].lower(),(b or '').split()[0].lower() if b else ''
        if a!=b and not (a in (None,0,[],'') and b in (None,0,[],'')): diff.append((k,a,b))
    if not diff: ok+=1
    else:
        print(g['id'],'; '.join(f'{k}: надо {a!r} / haiku {b!r}' for k,a,b in diff)[:600])
        for k,_,_ in diff: fails[k]=fails.get(k,0)+1
print('ПОЛНОСТЬЮ ВЕРНО',ok,'из',len(gold)); print(fails)
