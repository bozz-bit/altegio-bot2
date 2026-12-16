import os
D=os.path.dirname(os.path.abspath(__file__))
s=open(os.path.join(D,'recover283.py'),encoding='utf8').read()
def rep(a,b):
    global s
    assert a in s,a[:60]
    s=s.replace(a,b)
rep("LOC,APPT,DOC=1309808,686315944,784182441","LOC,APPT,DOC=1345570,686994419,784951721\nCERT_ITEM,SERV_ITEM,ZERO_ITEM,NEWBAL,CASH=657814022,909564093,908925492,400000,600000")
rep("""    if set(items)!={657809767,908150803} or items[657809767]['cost_to_pay_total']!=50000 or items[908150803]['cost_to_pay_total']!=200000:fail('items')
    lt=st['loyalty_transactions']
    if {t['id'] for t in lt}!={183356903,183356904} or sum(t['amount'] for t in lt)!=50000 or any(t['loyalty_certificate_id']!=3478200 or t['type_id']!=8 for t in lt):fail('loyalty tx')""",
"""    if set(items)!={CERT_ITEM,SERV_ITEM,ZERO_ITEM} or items[CERT_ITEM]['cost_to_pay_total']!=NEWBAL or items[SERV_ITEM]['cost_to_pay_total']!=250000 or items[ZERO_ITEM]['cost_to_pay_total']!=0:fail('items')
    lt=st['loyalty_transactions']
    OLD=lt[0]['loyalty_certificate_id'] if lt else None
    if {t['id'] for t in lt}!={183357582,183357583} or round(sum(t['amount'] for t in lt),2)!=CASH//12 or any(t['loyalty_certificate_id']!=OLD or t['type_id']!=8 for t in lt) or OLD in (None,3485948):fail('loyalty tx')
    print('old cert',OLD)""")
rep("""        if due(sale)!=200000:fail('due')
        methods=[m for m in sale['payment_methods'] if m.get('slug')=='account' and m.get('account_id')==2654570 and m.get('is_applicable') is True]
        if len(methods)!=1 or (methods[0].get('account') or {}).get('is_cash') is not True or methods[0].get('applicable_amount')<200000:fail('cash method')
        await check_card(alt,appt,3478200,0)
        if not APPLY:print('DRY: would pay cash 200000');return""",
"""        if due(sale)!=CASH:fail('due')
        methods=[m for m in sale['payment_methods'] if m.get('slug')=='account' and m.get('is_applicable') is True and (m.get('account') or {}).get('is_cash') is True]
        print('cash methods',[(m.get('account_id'),(m.get('account') or {}).get('title')) for m in methods])
        if len(methods)!=1 or methods[0].get('applicable_amount')<CASH:fail('cash method')
        ACC=methods[0]['account_id']
        await check_card(alt,appt,OLD,0)
        if not APPLY:print('DRY: would pay cash',CASH,'to',ACC);return""")
rep("json={'payment':{'method':{'slug':'account','account_id':2654570},'amount':200000}}","json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':CASH}}")
rep("""        if due(sale)!=0 or sum(t['amount'] for t in pay)!=200000 or any(t.get('account_id')!=2654570 or t.get('sale_item_id') not in items for t in pay) or {t['id'] for t in st['loyalty_transactions']}!={183356903,183356904}:""",
"""        if due(sale)!=0 or round(sum(t['amount'] for t in pay),2)!=CASH or any(t.get('account_id')!=ACC or t.get('sale_item_id') not in items for t in pay) or {t['id'] for t in st['loyalty_transactions']}!={183357582,183357583}:""")
rep("""    elif due(sale)!=0 or sum(t['amount'] for t in pay)!=200000:fail('unexpected cash state')""","""    elif due(sale)!=0 or round(sum(t['amount'] for t in pay),2)!=CASH:fail('unexpected cash state')""")
rep("c.get('goods_transaction_id')==657809767","c.get('goods_transaction_id')==CERT_ITEM")
rep("await check_card(alt,appt,new[0]['id'],50000)","await check_card(alt,appt,new[0]['id'],NEWBAL)")
rep("financial_context(alt,raw,None,None,50000,","financial_context(alt,raw,None,None,NEWBAL,")
rep("'пред 50000'","'пред 400000'")
for k in ['657809767','908150803','183356903','3478200','2654570']:
    assert k not in s,k
open(os.path.join(D,'recover289.py'),'w',encoding='utf8').write(s)
print('written')
