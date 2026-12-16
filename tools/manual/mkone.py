import sys
P='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
s=open(P+'rev10b.py',encoding='utf-8').read()
head,rest=s.split('\nC={\n',1); tail=rest[rest.index('}\nst=Store'):]
cid=sys.argv[1]; old,new=sys.argv[2],sys.argv[3]
line=[l for l in s.splitlines() if l.startswith(cid+':')][0]
assert old in line,line
line=line.replace(old,new)
s2=s.replace([l for l in s.splitlines() if l.startswith(cid+':')][0],line)
open(P+'rev10b.py','w',encoding='utf-8').write(s2)
open(P+'one.py','w',encoding='utf-8').write(head+'\nC={\n'+line+'\n'+tail)
print(line)
