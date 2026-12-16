# usage: redo11.py <cid>...  — re-inject rev11 parses for given cases (history reset), go
import sys,re,sqlite3
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
ids=set(sys.argv[1:])
src=open(S+'rev11.py',encoding='utf-8').read()
head,rest=src.split('\nC={',1);body,tail=rest.split('\n}\n',1)
lines=[l for l in body.split('\n') if l.split(':')[0] in ids]
tail=tail.replace("('queued','manual_review')","('queued','manual_review','needs_answer','blocked')")
db=sqlite3.connect('data/bot.sqlite3')
with db: db.executemany("update auto_cases set history='[]' where id=? and state in ('needs_answer','queued','blocked')",[(int(i),) for i in ids])
sys.argv=[sys.argv[0],'go']
exec(head+'\nC={\n'+'\n'.join(lines)+'\n}\n'+tail)
