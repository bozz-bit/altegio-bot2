"""Patch a single, unambiguous payment-method answer from an exact cached extraction."""
import re

from schemas import Report


METHOD=r'(?:нал(?:ичные|ичными|ичка|ичкой)?|перевод(?:ом)?(?:\s+на\s+карту)?|на\s+карту|картой)'
AMOUNT=r'\d(?:[\d .]*\d)?'


def method_question(text,total):
    text=re.sub(r'^\s*\d+[.)]\s+','',text.strip().casefold())
    if '\n' in text or text.count('?')>1 or not re.search(r'способ\s+оплат|налич\w*.*или.*перевод|перевод\w*.*или.*налич',text):
        return False
    if re.search(r'долг|остаток|сертифик|залог|депозит|предоплат|дат[ауы]|время|сколько|сумм|означает|исправ|покуп|откры|не найден|касс|недоступ|ошиб|altegio',text):
        return False
    amounts=[int(re.sub(r'[ .]','',m)) for m in re.findall(AMOUNT,text)]
    return all(n==total for n in amounts)


def patch_payment_method(text,question,previous):
    prior=Report.model_validate(previous)
    total=prior.total
    if not total or prior.payments or not prior.membership_visit or not (prior.membership_topup or prior.membership_purchase):
        return None
    if prior.pledge or prior.deposit_used or prior.promo or prior.main_services:
        return None
    if not method_question(question,total) or any(not method_question(q,total) for q in prior.questions):
        return None
    reply=text.strip().casefold().rstrip('!').strip()
    match=re.fullmatch(r'(?:оплата\s*[:—-]?\s*)?(?:('+AMOUNT+r')\s+)?('+METHOD+r')(?:(?:\s*[:—-]\s*|\s+)('+AMOUNT+r'))?\.?',reply)
    if not match:return None
    values=[int(re.sub(r'[ .]','',m)) for m in (match[1],match[3]) if m]
    if any(n!=total for n in values):return None
    result=prior.model_dump()
    result.update(payments=[{'method':'cash' if match[2].startswith('нал') else 'transfer','amount':total}],questions=[])
    return Report.model_validate(result).model_dump()
