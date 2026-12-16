import asyncio,json,sqlite3,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
import report_parser as rp
db=sqlite3.connect('file:data/bot.sqlite3?mode=ro',uri=True)
h,nt=db.execute('SELECT history,next_text FROM auto_cases WHERE id=?',(int(sys.argv[1]),)).fetchone()
msgs=rp.report_messages(nt,json.loads(h))
async def main():
    for model in (rp.MODEL,):
        r=await rp.client().chat.completions.create(model=model,messages=rp.chat_messages(msgs),max_tokens=4000,temperature=0)
        c=r.choices[0].message.content
        print('==',model,r.choices[0].finish_reason);print(c[:1200])
        try: rp.expand_report(rp.extract_json(c)); print('OK')
        except Exception as e: print('ERR',type(e).__name__,str(e)[:1500])
asyncio.run(main())
