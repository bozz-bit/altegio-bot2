"""Owner's location policy; never sent to the report AI."""
import re

NO_NEXT_LOCATIONS=frozenset({759379,960963,931882})  # Сагадат, Шакарима, Кызылорда.


def skip_reason(location,*,guest=False):
    return 'unlinked_client' if guest else 'location_policy' if location in NO_NEXT_LOCATIONS else None


def booking_only_question(text):
    future=re.search(r'следующ|след\.?\s*(?:запис|визит|сеанс)',text,re.I)
    other=re.search(r'текущ|сегодня|оплат|сумм|цен|стоим|долг|залог|сертифик|депозит|предоплат|абонемент',text,re.I)
    return bool(future and not other)
