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


def meaningful_prepayment(amount):
    return amount if amount is not None and amount >= COMMENT_MINIMUM else None
