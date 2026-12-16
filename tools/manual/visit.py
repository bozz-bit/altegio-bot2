import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    raw=await a._raw_record(int(sys.argv[2]))
    print('att',raw.get('attendance'),'comment',repr(raw.get('comment')),'goods',raw.get('goods_transactions'))
    docs=[d for d in raw.get('documents',[]) if d.get('type_id')==7]
    print('docs',[(d['id'],d.get('is_sale_bill_printed')) for d in docs])
    from visit_checkout import due
    for d in docs:
        s=await a._sale(d['id']);st=s['state']
        for k in ('items','payment_transactions','loyalty_transactions'):
            print(k,[{x:r.get(x) for x in ('id','service_id','good_id','title','cost_to_pay_total','amount','sale_item_id','account_id')} for r in st[k]])
        print('due',due(s))
asyncio.run(main())
