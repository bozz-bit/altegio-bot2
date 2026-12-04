"""Small AI-only transport. The full Report remains the validation boundary."""
import re
from typing import Literal

from pydantic import BaseModel,ConfigDict

from schemas import Report

VERSION=1


class WireModel(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)

    @classmethod
    def model_json_schema(cls,*args,**kwargs):
        schema=super().model_json_schema(*args,**kwargs)
        def strip(value):
            if isinstance(value,dict):
                value.pop('title',None)
                for child in value.values():strip(child)
            elif isinstance(value,list):
                for child in value:strip(child)
        strip(schema)
        return schema


class Item(WireModel):
    n:str
    p:int


class Pay(WireModel):
    m:Literal['cash','transfer']
    a:int


class Money(WireModel):
    deposit:int
    pledge:int
    method:Literal['cash','transfer']|None
    total:int|None
    debt:int|None
    prepay:int|None
    before:int|None


class Ab(WireModel):
    name:str|None
    total:int|None
    session:int|None
    price:int|None
    cert:int|None


class Next(WireModel):
    date:str|None
    time:str|None
    service:str|None


class Learn(WireModel):
    t:str
    r:str
    e:str
    k:Literal['terminology','format','lookup_preference']


class CompactReport(WireModel):
    name:str|None
    time:str|None
    date:str|None
    services:list[Item]
    flags:list[Literal['promo','ab','new','topup']]
    pay:list[Pay]
    sums:Money|None
    ab:Ab|None
    next:Next|None
    learn:list[Learn]
    ask:list[str]


def parse_day(value):
    if value is None:return None
    match=re.fullmatch(r'(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?',value)
    if not match:raise ValueError('Некорректный формат даты в ответе ИИ.')
    return dict(day=int(match[1]),month=int(match[2]),year=int(match[3]) if match[3] else None)


def expand_report(value):
    short=value if isinstance(value,CompactReport) else CompactReport.model_validate(value)
    if len(short.flags)!=len(set(short.flags)):
        raise ValueError('ИИ вернул повторяющиеся признаки отчёта.')
    sums,ab,nv=short.sums,short.ab,short.next
    next_date=parse_day(nv.date) if nv else None
    questions=list(short.ask)
    if nv and nv.time is not None and next_date is None:
        questions.append('Укажите дату следующего визита для указанного времени.')
    body=dict(client=short.name,time=short.time,report_date=parse_day(short.date),
              main_services=[dict(name=s.n,price=s.p) for s in short.services],
              promo='promo' in short.flags,membership_visit='ab' in short.flags,
              membership_purchase='new' in short.flags,membership_topup='topup' in short.flags,
              payments=[dict(method=p.m,amount=p.a) for p in short.pay],
              deposit_used=sums.deposit if sums else 0,pledge=sums.pledge if sums else 0,
              pledge_method=sums.method if sums else None,total=sums.total if sums else None,
              debt=sums.debt if sums else None,prepayment_left=sums.prepay if sums else None,
              debt_before=sums.before if sums else None,
              membership_type_name=ab.name if ab else None,membership_total_visits=ab.total if ab else None,
              membership_session=ab.session if ab else None,membership_price=ab.price if ab else None,
              certificate_used=ab.cert if ab else None,
              next_visit=dict(next_date,time=nv.time) if next_date else None,
              next_service=nv.service if nv else None,
              learning_notes=[dict(trigger=n.t,rule=n.r,evidence=n.e,kind=n.k) for n in short.learn],questions=questions)
    # All original bounds, strict numbers, times, list limits and text constraints
    # are checked here, before the result can reach rules, matching or Altegio.
    return Report.model_validate(body).model_dump()


def compact_report(value):
    """Extraction fixture conversion, excluding internal service_description from binding."""
    r=value if isinstance(value,Report) else Report.model_validate(value)
    def day(v):
        return f'{v.day:02}.{v.month:02}'+(f'.{v.year}' if v.year else '') if v else None
    money=Money(deposit=r.deposit_used,pledge=r.pledge,method=r.pledge_method,total=r.total,
                debt=r.debt,prepay=r.prepayment_left,before=r.debt_before)
    ab=Ab(name=r.membership_type_name,total=r.membership_total_visits,session=r.membership_session,
          price=r.membership_price,cert=r.certificate_used)
    return CompactReport(name=r.client,time=r.time,date=day(r.report_date),
        services=[Item(n=s.name,p=s.price) for s in r.main_services],
        flags=[name for name,on in (('promo',r.promo),('ab',r.membership_visit),('new',r.membership_purchase),('topup',r.membership_topup)) if on],
        pay=[Pay(m=p.method,a=p.amount) for p in r.payments],
        sums=money if any(v is not None and v!=0 for v in money.model_dump().values()) or any(v is not None for v in (r.total,r.debt,r.prepayment_left,r.debt_before)) else None,
        ab=ab if any(v is not None for v in ab.model_dump().values()) else None,
        next=Next(date=day(r.next_visit),time=r.next_visit.time if r.next_visit else None,service=r.next_service) if r.next_visit or r.next_service else None,
        learn=[Learn(t=n.trigger,r=n.rule,e=n.evidence,k=n.kind) for n in r.learning_notes],ask=r.questions).model_dump()
