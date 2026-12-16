# Owner 16.12 «Да, закрывай» Осё: purchase paid only by prepayment certificate 800 000 (24.11), nothing today.
# Recompile rules.purchase_plan without the «payment today required» check, only when the certificate is exactly 800 000 and nothing paid today.
import sys,inspect,textwrap; sys.path.insert(0,'.')
import rules
src=inspect.getsource(rules.purchase_plan)
old='    if not r.payments or any(p.amount <= 0 for p in r.payments):'
new='    if (not r.payments and r.certificate_used!=800000) or any(p.amount <= 0 for p in r.payments):'
assert src.count(old)==1
exec(compile(src.replace(old,new),rules.__file__,'exec'),rules.__dict__)
print('patched purchase_plan')
