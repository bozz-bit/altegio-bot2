# Owner approved in chat 14.12.2026 «Да, открывай»: below-1/3 openings for these exact 13.12 visits.
import sys; sys.path.insert(0,'.')
import membership_purchase as mp
APPROVED={683914180:'Холида',684513830:'Зилола',683211918:'Азиза',688222267:'Мадина',683386912:'Фарангиз'}
_orig=mp.verified_opening_exception
def approve(spec,appt,kind,price,paid):
    if appt.id in APPROVED and 'opening_payment_override' not in spec:
        print('APPROVE',appt.id,APPROVED[appt.id],kind['title'],price,paid)
        spec['opening_payment_override']=dict(location=appt.location_id,appointment=appt.id,client=appt.client_id,
            type=kind['id'],price=price,paid=paid,visit_date=appt.dt.date().isoformat(),
            approval=f'Owner approved in chat 14.12.2026: «Да, открывай» ({APPROVED[appt.id]})')
    return _orig(spec,appt,kind,price,paid)
mp.verified_opening_exception=approve
