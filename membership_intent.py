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
