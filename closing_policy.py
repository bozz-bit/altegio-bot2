"""Shared owner-approved accounting display rules; balances are never rounded away."""
COMMENT_MINIMUM = 10_000


def debt_suffix(amount):
    return f' долг {amount}' if amount is not None and amount >= COMMENT_MINIMUM else ''


def meaningful_prepayment(amount):
    return amount if amount is not None and amount >= COMMENT_MINIMUM else None
