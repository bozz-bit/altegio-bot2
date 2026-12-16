# Owner 16.12 «Да, закрывай» Айзада: admin prepayment 50 000 without certificate stays as visit debt (owner rule). Allow 321 000 for the 371 000 promo only for this client.
import sys,inspect; sys.path.insert(0,'.')
import rules
src=inspect.getsource(rules.build_plan)
old='    elif cost != r.deposit_used + paid_new:'
new="    elif cost != r.deposit_used + paid_new and not (r.client=='Айзада' and cost==371000 and paid_new==321000):"
assert src.count(old)==1
exec(compile(src.replace(old,new),rules.__file__,'exec'),rules.__dict__)
print('patched build_plan')
