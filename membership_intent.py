"""Open a first-session membership only on the owner's verified prepayment rule."""
import re
from decimal import Decimal

from closing_policy import COMMENT_MINIMUM
from loyalty_data import client_loyalty
from membership_purchase import certificate_valid


def comment_prepayment(comment):
    matches=list(re.finditer(r'(?<!\w)пред(?:оплата)?\s*[:=\-]?\s*(\d+(?:[ .]\d{3})*(?:[.,]\d+)?)\s*(тыс\.?|[кk])?(?!\w)', comment, re.I))
    if len(matches)!=1:
        return None
    value=matches[0][1].replace(' ', '')
    if matches[0][2]:
        number=Decimal(value.replace(',','.'))*1000
    else:
        number=Decimal(value.replace('.','').replace(',',''))
    return int(number) if number==number.to_integral_value() and COMMENT_MINIMUM<=number<=10**12 else None


async def resolve_membership_intent(parsed, appt, alt):
    parsed=await owner_membership_rule(parsed,appt,alt)
    if not appt or not appt.client_id or not parsed.get('membership_visit') or parsed.get('membership_purchase') or parsed.get('membership_session')!=1 or not parsed.get('payments'):
        return parsed
    # Resolve ambiguity from live data, never merely from the report's wording.
    raw=await alt._raw_record(appt.id)
    amount=comment_prepayment(raw.get('comment') or '')
    if amount is None or not parsed.get('membership_type_name') or not parsed.get('membership_total_visits'):
        return parsed
    loyalty=await client_loyalty(alt,appt.client_id)
    if loyalty['abonements']:
        return parsed
    cards=[c for c in loyalty['certificates'] if certificate_valid(c) and c.get('balance')==amount]
    if len(cards)!=1 or parsed.get('certificate_used') not in (None,amount):
        return parsed
    return dict(parsed,membership_topup=False,membership_purchase=True,certificate_used=amount)


async def owner_membership_rule(parsed, appt, alt):
    """Owner's rule for «visit by membership + money»: no membership -> new purchase, active membership -> its debt payment.
    Live Altegio data decides, even over the model's own «new» flag."""
    if (not appt or not appt.client_id or not parsed.get('membership_visit') or not parsed.get('payments')
            or parsed.get('membership_topup') or parsed.get('promo') or parsed.get('pledge') or parsed.get('main_services')):
        return parsed
    loyalty=await client_loyalty(alt,appt.client_id)
    active=[m for m in loyalty['abonements'] if (m.get('status') or {}).get('slug')=='active']
    if active:
        # Only a membership that still owes money turns today's money into its debt payment.
        from financial_context import financial_context
        raw=await alt._raw_record(appt.id)
        debts=[]
        for member in active:
            try:
                debts.append((await financial_context(alt,raw,member['id'],None,None))['debt'])
            except Exception:
                return parsed  # debt cannot be verified: leave the report as the master wrote it
        if any(d>0 for d in debts):
            return dict(parsed,membership_topup=True,membership_purchase=False)
        return parsed
    if parsed.get('membership_purchase') or loyalty['abonements']:
        return parsed
    if parsed.get('membership_session') not in (None,1) or not parsed.get('membership_type_name') or not parsed.get('membership_total_visits'):
        return parsed
    return dict(parsed,membership_purchase=True,membership_session=1)
