"""Owner's location policy; never sent to the report AI."""
import re

NO_NEXT_LOCATIONS=frozenset({759379,960963,931882})  # Сагадат, Шакарима, Кызылорда.


def skip_reason(location,*,guest=False,self_booking=False):
    return 'unlinked_client' if guest else 'location_policy' if location in NO_NEXT_LOCATIONS else 'client_self_booking' if self_booking else None


def client_books_self(messages):
    from report_parser import explicit_next_visit
    if explicit_next_visit(messages) is not None:return False
    texts=[' '.join(m['content'].casefold().split()) for m in messages if m['role']=='user']
    return any(re.search(r'(?<!не )сам[а]?\s+(?:напишет|запишется|позвонит)|без\s+следующ(?:ей|его)\s+(?:записи|визита)',t) for t in texts)


def booking_only_question(text):
    future=re.search(r'следующ|след\.?\s*(?:запис|визит|сеанс)',text,re.I)
    other=re.search(r'текущ|сегодня|оплат|сумм|цен|стоим|долг|залог|сертифик|депозит|предоплат|абонемент',text,re.I)
    return bool(future and not other)
