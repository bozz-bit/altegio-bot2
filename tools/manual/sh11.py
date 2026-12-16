import sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from parser_wire import expand_report
from rules import build_plan
from datetime import date
D='11.12.2026'
def S(deposit=None,pledge=None,method=None,total=None,debt=None,prepay=None,before=None):
    return dict(deposit=deposit,pledge=pledge,method=method,total=total,debt=debt,prepay=prepay,before=before)
def AB(name,total=None,session=None,price=None,cert=None):return dict(name=name,total=total,session=session,price=price,cert=cert)
def N(date,time,service):return dict(date=date,time=time,service=service)
def R(name,time,services=(),flags=(),pay=(),sums=None,ab=None,next=None):
    return dict(name=name,time=time,date=D,services=[dict(n=n,p=p) for n,p in services],flags=list(flags),
                pay=[dict(m=m,a=a) for m,a in pay],sums=sums,ab=ab,next=next,learn=[],ask=[])
P=['promo']; A=['ab']; T=['ab','topup']; NEW=['ab','new']
# msg_id: (appointment, text-message-id, parse)
C={
13999:(685743319,R('Наиля','10:00',[],A,[],None,AB('Отбеливание Комплекс 3',None,None),N('26.12.2026','10:00','Отбеливание Комплекс 3'))),
14000:(680555052,R('Светлана Чернышева','11:00',[],A,[],None,AB('Комплекс 1',None,None),N('15.01.2027','12:00','Комплекс 1'))),
14001:(678946445,R('Севара','11:35',[],A,[],None,AB('Комплекс 1',None,None),N('16.01.2027','13:00','Комплекс 1'))),
14002:(677669874,R('Сечина Наталья','13:00',[],A,[],None,AB('Комплекс 2',None,None),None)),
14003:(686925612,R('Дильнаво','13:40',[('Акция Все тело без ограничений',500000)],P,[('transfer',450000)],S(deposit=50000,pledge=300000,method='transfer',total=750000),None,N('08.01.2027','12:00','Комплекс 5'))),
14005:(687851745,R('Нигина','16:00',[],A,[],None,AB('Комплекс 2',None,None),None)),
14006:(684653448,R('Диёра','16:50',[],T,[('cash',820000)],S(total=820000),AB('Комплекс 1',5,None,2662000),N('05.03.2027','10:00','Комплекс 1'))),
14008:(681443277,R('Мунисахон','17:10',[],A,[],None,AB('Комплекс 6',None,None),N('18.01.2027','19:00','Комплекс 6'))),
14012:(686598164,R('Саида','19:15',[],T,[('transfer',474480)],S(total=474480,debt=0),AB('Комплекс 2',7,None,4029480),N('27.01.2027','18:00','Комплекс 2'))),
14014:(683436375,R('Сабина','20:00',[],A,[],None,AB('Комплекс 5',None,None),N('19.01.2027','20:00','Комплекс 5'))),
}
if __name__=='__main__':
    for k,(ap,body) in C.items():
        p=expand_report(body)
        try:
            pl=build_plan(p,date(2026,12,11),1188295)
            print(k,body['name'],'Q:',pl.questions,'| steps:',[s.title for s in pl.steps] if hasattr(pl.steps[0] if pl.steps else None,'title') else [getattr(s,'kind',s) for s in pl.steps])
        except Exception as e: print(k,'ERR',repr(e)[:300])
