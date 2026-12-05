"""Shared owner-approved accounting display rules; balances are never rounded away."""
COMMENT_MINIMUM = 10_000


def opening_payment_enough(price, paid):
    return paid * 3 >= price


def debt_suffix(amount):
    return f' долг {amount}' if amount is not None and amount >= COMMENT_MINIMUM else ''


def meaningful_prepayment(amount):
    return amount if amount is not None and amount >= COMMENT_MINIMUM else None
