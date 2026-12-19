"""Shared owner-approved accounting display rules; balances are never rounded away."""
from business_policy import PARAMETERS

COMMENT_MINIMUM = PARAMETERS['minor_balance_threshold']
PRICE_ROUNDING = PARAMETERS['price_rounding']
OPENING_FRACTION=f"{PARAMETERS['opening_payment_numerator']}/{PARAMETERS['opening_payment_denominator']}"


def minimum_opening_payment(price):
    denominator=PARAMETERS['opening_payment_denominator']
    return (price*PARAMETERS['opening_payment_numerator']+denominator-1)//denominator


def opening_payment_enough(price, paid):
    return paid * PARAMETERS['opening_payment_denominator'] >= price * PARAMETERS['opening_payment_numerator']


def debt_suffix(amount):
    return f' долг {amount}' if amount is not None and amount >= COMMENT_MINIMUM else ''


# Owner 18.12.2026: never «ост 0/7» — a finished membership is written «абонемент закончился».
FINISHED_MEMBERSHIP = 'абонемент закончился'


def finished_membership(comment):
    import re
    if not comment:
        return comment
    comment = re.sub(r'(?:ост\s*)?(?<!\d)0/\d+\+(\d+)', lambda m: f'{FINISHED_MEMBERSHIP}, подарок {m.group(1)}', comment)
    return re.sub(r'(?:ост\s*)?(?<!\d)0/\d+', FINISHED_MEMBERSHIP, comment).strip()


def meaningful_prepayment(amount):
    return amount if amount is not None and amount >= COMMENT_MINIMUM else None


# Masters send the evening report after midnight (00:36 for a 16:00 visit). Without a written
# date such a message belongs to the previous working day, not to the day it arrived. Owner rule: until 08:00 local.
NIGHT_REPORT_HOUR = 8


def report_send_day(stamp, tz):
    from datetime import datetime, timedelta
    local = datetime.fromisoformat(stamp).astimezone(tz)
    return (local - timedelta(hours=NIGHT_REPORT_HOUR)).date()
