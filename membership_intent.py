"""Open a first-session membership only on the owner's verified prepayment rule."""
import re
from decimal import Decimal

from closing_policy import COMMENT_MINIMUM
from loyalty_data import client_loyalty
from membership_purchase import certificate_valid, potentially_redeemable
from visit_closing import integer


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
    if (not appt or not appt.client_id or not parsed.get('membership_visit')
            or parsed.get('membership_topup') or parsed.get('promo') or parsed.get('pledge') or parsed.get('main_services')):
        return parsed
    try:
        loyalty=await client_loyalty(alt,appt.client_id)
    except Exception:
        if parsed.get('payments'):
            raise
        return parsed  # a plain session report: loyalty cannot be read, the visit closes as the master wrote it
    active=[m for m in loyalty['abonements'] if (m.get('status') or {}).get('slug')=='active']
    if active and not parsed.get('payments'):
        return parsed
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
    if potentially_redeemable(loyalty['abonements']) or not parsed.get('membership_type_name') or not parsed.get('membership_total_visits'):
        return parsed
    # A reported session with no membership becomes session one. The checkout
    # verifies the client's loyalty and funds again before applying any exception.
    opened=dict(parsed,membership_purchase=True,membership_session=1)
    if not parsed.get('payments') and not parsed.get('certificate_used'):
        prepaid=sum(integer(c.get('balance')) for c in loyalty['certificates'] if certificate_valid(c))
        if prepaid<=0:
            return parsed
        opened['certificate_used']=prepaid
    return opened


def apply_visit_rules(plan, original, resolved, messages):
    """Only a session converted by live loyalty lookup can bypass the minimum."""
    if (plan.membership_purchase and original.get('membership_visit')
            and not original.get('membership_purchase') and not original.get('membership_topup')
            and resolved.get('membership_purchase') and resolved.get('membership_session') == 1
            and resolved.get('membership_type_name') and resolved.get('membership_total_visits')):
        plan.membership_purchase['nothing_to_redeem'] = True

    advance = plan.membership_advance
    if advance and advance.get('promo_price'):
        # Keep this decision independent of the AI schema. Include original report
        # and user clarifications, never bot questions containing suggested wording.
        texts = [m['content'] for m in messages if m.get('role') == 'user']
        texts.extend(s.get('name') or '' for s in original.get('main_services') or [])
        repeat = r'\b(?:повтор\w*\s+(?:по\s+)?акци\w*|акци\w*\s+повтор\w*|повторн\w+\s+клиент\w*)\b'
        if any(re.search(repeat, text, re.I) for text in texts):
            advance.pop('promo_price')
