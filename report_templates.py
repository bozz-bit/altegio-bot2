"""Zero-token extraction for complete, known membership-only report formats.

Every nonempty line must be recognised. Cash/transfer top-ups and explicit debt
balances are supported; unknown operations and clarification conversations use AI.
"""
import re

from schemas import Report

VERSION = 3
SUPPORTED_MEMORIES={'проплата':'«Проплата» без суммы означает, что абонемент оплачен раньше и новых денег за него сегодня не получали. Отдельные оплаты за бритьё сохраняются как дополнительные услуги и сегодняшние платежи.'}
DATE = r'(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?'
TIME = r'([01]?\d|2[0-3])[:.]([0-5]\d)'


def day_month(match):
    year = int(match[3]) if match[3] else None
    return {'day':int(match[1]), 'month':int(match[2]), 'year':year+2000 if year and year<100 else year}


def parse_template(text, *, history=None):
    if history or not isinstance(text,str) or len(text)>12000:
        return None
    parsed = dict(client=None,time=None,report_date=None,main_services=[],promo=False,
                  deposit_used=0,payments=[],membership_visit=True,pledge=0,
                  next_service=None,next_visit=None,total=None,questions=[])
    member = False
    balances, payment_lines = [], []
    for line_index,original in enumerate(text.splitlines()):
        line = original.strip()
        if not line:
            continue
        if line.casefold()=='визит по абонементу':
            if member:return None
            member=True
            continue
        named=re.fullmatch(r'Имя(?:\s+клиента)?\s*:\s*([А-ЯЁA-Zа-яёa-zӘәҒғҚқҢңӨөҰұҮүҺһІі]+(?:[- ][А-ЯЁA-Zа-яёa-zӘәҒғҚқҢңӨөҰұҮүҺһІі]+){0,2})',line,re.I)
        if named:
            if parsed['client']:return None
            parsed['client']=named[1]
            continue
        labelled_time=re.fullmatch(r'Время(?:\s+визита)?\s*:\s*'+TIME,line,re.I)
        if labelled_time:
            if parsed['time']:return None
            parsed['time']=f'{int(labelled_time[1]):02}:{labelled_time[2]}'
            continue
        kind=re.fullmatch(r'Комплекс\s*:\s*(\d+)\s+на\s+(\d+)\s+сеанс(?:а|ов)?',line,re.I)
        if kind:
            if parsed.get('membership_type_name') or not 1<=int(kind[2])<=1000:return None
            parsed.update(membership_type_name=f'Комплекс {int(kind[1])}',membership_total_visits=int(kind[2]))
            continue
        rd = re.fullmatch(r'(?:Дата(?:\s+визита)?\s*:?\s*|За\s+)' + DATE, line, re.I)
        bare_date = re.fullmatch(DATE,line) if not parsed['client'] else None
        if rd or bare_date:
            value=day_month(rd or bare_date)
            if parsed['report_date'] and parsed['report_date']!=value:
                return None
            parsed['report_date']=value
            continue
        nv = re.fullmatch(r'(?:След(?:ующая|ующий)?\.?\s*(?:при[её]м|сеанс|визит|приход|процедура)|Дата\s+след\.?\s*визита)\s*:?\s*' + DATE + r'(?:\s+(?:в\s+)?' + TIME + r')?',line,re.I)
        if nv:
            if parsed['next_visit']:
                return None
            parsed['next_visit']=dict(day_month(nv),time=f'{int(nv[4]):02}:{nv[5]}' if nv[4] else None)
            continue
        money=re.fullmatch(r'(?:Оплата\s+)?(нал(?:ичные|ичными|ичка)?|перевод(?:ом)?)(?:\s+на\s+карту)?(?:\s*:\s*|-\s*|\s+)(\d[\d .]*\d|\d)',line,re.I)
        if money:
            parsed['payments'].append({'method':'cash' if money[1].casefold().startswith('нал') else 'transfer',
                                       'amount':int(re.sub(r'[ .]','',money[2]))})
            payment_lines.append(line_index)
            continue
        balance=re.fullmatch(r'(Остаток(?:\s+за\s+аб)?|Долг(?:\s+до\s+оплаты)?)(?:\s*:\s*|-\s*|\s+)(\d[\d .]*\d|\d)',line,re.I)
        if balance:
            balances.append((line_index,balance[1].casefold(),int(re.sub(r'[ .]','',balance[2]))))
            continue
        total=re.fullmatch(r'(?:Итого|Общ(?:ая\s+оплата|ий)?)(?:\s*:\s*|-\s*|\s+)(\d[\d .]*\d|\d)',line,re.I)
        if total:
            if parsed['total'] is not None:
                return None
            parsed['total']=int(re.sub(r'[ .]','',total[1]))
            continue
        if line.casefold() in ('полностью оплачен','полностью оплачено','полностью оплачена','оплата закрыта','проплата'):
            if parsed.get('debt') is not None:
                return None
            parsed['debt']=0
            continue
        shorthand=re.fullmatch(r'(\d+)\s*[сc]\s*(?:(зона)\s*(XL|XЛ|ХЛ|S|С|M|М|L|Л)|(\d+))\s*/\s*(\d+)\s*[-—–]\s*(\d[\d .]*\d)',line,re.I)
        explicit=re.fullmatch(r'По\s*аб(?:онементу)?\s*(?:[N№]\s*(\d+)\s+(\d+)\s*/\s*(\d+))?',line,re.I)
        if shorthand or explicit:
            if member:
                return None
            member=True
            if shorthand:
                session,total=int(shorthand[1]),int(shorthand[5])
                parsed.update(membership_session=session,membership_total_visits=total,
                              membership_type_name=f'Зона {shorthand[3].upper().translate(str.maketrans({"Х":"X","Л":"L","М":"M","С":"S"}))}' if shorthand[2] else f'Комплекс {int(shorthand[4])}',
                              membership_price=int(re.sub(r'[ .]','',shorthand[6])))
            elif explicit[1]:
                session,total=int(explicit[2]),int(explicit[3])
                parsed.update(membership_session=session,membership_total_visits=total,
                              membership_type_name=f'Комплекс {int(explicit[1])}')
            else:
                continue
            if not 1<=session<=total<=1000:
                return None
            continue
        tm = re.fullmatch(TIME,line)
        if tm:
            if parsed['time']:
                return None
            parsed['time']=f'{int(tm[1]):02}:{tm[2]}'
            continue
        name=re.fullmatch(r'([А-ЯЁA-Zа-яёa-z]+(?:[- ][А-ЯЁA-Zа-яёa-z]+){0,2})(?:\s+'+TIME+r')?',line)
        if name and parsed['client'] is None:
            parsed['client']=name[1]
            if name[2]:
                if parsed['time']:
                    return None
                parsed['time']=f'{int(name[2]):02}:{name[3]}'
            continue
        return None
    if not member or not parsed['client'] or not parsed['next_visit']:
        return None
    if payment_lines:
        parsed['membership_topup']=True
    for index,label,value in balances:
        if 'до оплаты' in label:
            field='debt_before'
        elif label!='остаток' or not payment_lines:
            field='debt'
        elif index<min(payment_lines):
            field='debt_before'
        elif index>max(payment_lines):
            field='debt'
        else:
            return None  # An intermediate balance between split payments needs interpretation.
        if parsed.get(field) is not None and parsed[field]!=value:
            parsed['questions'].append('В отчёте противоречат друг другу остатки долга или указание «полностью оплачен».')
        else:
            parsed[field]=value
    try:
        return Report.model_validate(parsed).model_dump()
    except ValueError:
        return None
