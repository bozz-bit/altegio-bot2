"""Corroborated name typo matching. Never chooses an ID through AI."""
import re
import unicodedata
from difflib import SequenceMatcher

from price_book import identity


_LATIN=[("o'",'у'),("oʻ",'у'),("g'",'г'),("gʻ",'г'),('sh','ш'),('ch','ч'),('yo','е'),('yu','ю'),('ya','я'),('ye','е'),('zh','ж'),('kh','х')]
_LETTER=str.maketrans({'a':'а','b':'б','d':'д','e':'е','f':'ф','g':'г','h':'х','i':'и','j':'ж','k':'к','l':'л','m':'м',
                       'n':'н','o':'о','p':'п','q':'к','r':'р','s':'с','t':'т','u':'у','v':'в','x':'х','y':'й','z':'з','w':'в','c':'с'})


def cyrillic(value):
    """«Durdonabonu» in Altegio and «Дурдонабону» in a report are one spelling."""
    if not re.search(r'[a-z]',value):return value
    for latin,cyr in _LATIN:value=value.replace(latin,cyr)
    return value.translate(_LETTER)


def normalized_name(value):
    folded=cyrillic(unicodedata.normalize('NFKC',value).casefold()).translate(str.maketrans({
        'ё':'е','ë':'е','э':'е','ә':'а','ғ':'г','қ':'к','ң':'н','ө':'о','ў':'у','ұ':'у','ү':'у','һ':'х','і':'и','ь':'','ъ':''}))
    folded=folded.replace('йо','е').replace('й','и')
    return ' '.join(re.findall(r'[^\W\d_]+',folded))


def one_edit(left,right):
    if abs(len(left)-len(right))>1:
        return False
    if len(left)==len(right):
        wrong=[i for i,(a,b) in enumerate(zip(left,right)) if a!=b]
        return len(wrong)==1 or (len(wrong)==2 and wrong[1]==wrong[0]+1 and left[wrong[0]]==right[wrong[1]] and left[wrong[1]]==right[wrong[0]])
    shorter,longer=(left,right) if len(left)<len(right) else (right,left)
    i=next((i for i,(a,b) in enumerate(zip(shorter,longer)) if a!=b),len(shorter))
    return shorter[i:]==longer[i+1:]


def service_words(name):
    return set(re.findall(r'[а-яa-z]+',name.casefold().replace('ё','е')))-{'по','акция','акции','за','сум','лэ'}


def service_agrees(parsed,appt):
    reported=[s['name'] for s in parsed.get('main_services',[])]
    if parsed.get('membership_type_name'):
        reported.append(parsed['membership_type_name'])
    for name in reported:
        for actual in appt.services:
            family=identity(name)
            if family and family==identity(actual['name']):
                return True
            words=service_words(name)
            if len(words)>=2 and words==service_words(actual['name']):
                return True
    return False


def corroborated_time(parsed,appt):
    from altegio import same_name
    from datetime import datetime
    if not parsed.get('time') or not same_name(parsed.get('client') or '',appt.client_name) or not service_agrees(parsed,appt):return False
    supplied=datetime.strptime(parsed['time'],'%H:%M')
    minutes=abs(supplied.hour*60+supplied.minute-appt.dt.hour*60-appt.dt.minute)
    return 0<minutes<=15


def corroborated_name(parsed,appt):
    from datetime import datetime
    left=normalized_name(parsed.get('client') or '')
    right=normalized_name(appt.client_name)
    supplied=parsed.get('time')
    if supplied and datetime.strptime(supplied,'%H:%M').strftime('%H:%M')==appt.dt.strftime('%H:%M'):
        # «Махмуджанова Зиннура» in the report, «Зиннура» in Altegio, at the exact booked time.
        short,full=sorted((left.split(),right.split()),key=len)
        if short and len(short)<len(full) and all(len(w)>=3 for w in short) and set(short)<=set(full):
            return True
    if ' ' not in left:
        right=right.split(' ')[0]
    if min(len(left),len(right))<3:
        return False
    supplied=parsed.get('time')
    time_matches=bool(supplied and datetime.strptime(supplied,'%H:%M').strftime('%H:%M')==appt.dt.strftime('%H:%M'))
    if supplied and not time_matches:
        return False
    agrees=service_agrees(parsed,appt)
    if not time_matches and not agrees:
        return False
    if left==right:
        return True  # ё/е, soft/hard sign, case and harmless separators.
    if time_matches and ' ' not in left and len(left)>=4 and right.startswith(left):
        return True  # Short form «Юлдуз» of «Юлдузхон» at the exact booked time.
    if min(len(left),len(right))<6 or not one_edit(left,right):
        return False  # Avoid merging short distinct names such as Алия / Алина.
    score=SequenceMatcher(None,left,right).ratio()
    return score>=(0.8 if time_matches else 0.9)
