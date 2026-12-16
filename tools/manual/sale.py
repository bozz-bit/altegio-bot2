import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    s=await a._sale(int(sys.argv[2]))
    st=s['state']
    for k in ('items','payment_transactions','loyalty_transactions'):
        print('==',k)
        for r in st[k]:
            print({x:r.get(x) for x in ('id','service_id','good_id','title','cost_to_pay_total','amount','sale_item_id','account_id','loyalty_certificate_id','type_id','document_id')})
    from visit_checkout import due
    print('due',due(s))
asyncio.run(main())
