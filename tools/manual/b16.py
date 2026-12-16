# Manual parses of 16.12.2026 reports, each approved by the owner in chat («Да, закрывай»).
import sys
sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
import sh11
sh11.D='16.12.2026'
def R(name,time,services=(),flags=(),pay=(),sums=None,ab=None,next=None):
    return dict(name=name,time=time,date='16.12.2026',services=[dict(n=n,p=p) for n,p in services],flags=list(flags),
                pay=[dict(m=m,a=a) for m,a in pay],sums=sums,ab=ab,next=next,learn=[],ask=[])
from sh11 import S,AB,N,P,A,T,NEW
B={}
B[1364297]=(-1004428516186,{
 2056:(688788494,R('Сарвиноз','13:00',[],NEW,[('cash',1220000)],S(total=1220000,debt=2440000),AB('Комплекс 5',5,1,3960000,300000),N('08.01.2027','13:00','Комплекс 5'))),
})
B[1357307]=(-1003825238752,{
 2871:(683850964,R('Мухлиса','09:30',[],NEW,[('cash',480000),('transfer',1299000)],S(total=1779000,debt=3468240),AB('Комплекс 4',9,1,5547240,300000),N('06.01.2027',None,'Комплекс 4'))),
})
