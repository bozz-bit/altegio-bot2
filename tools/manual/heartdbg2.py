import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
L=[(-1002440375095,15749)]
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for g,m in L:
        ms=await c.get_messages(g,ids=list(range(m-3,m+4))); f=[x for x in ms if x and x.grouped_id==ms[3].grouped_id][0]; print("  first",f.id,[(r.reaction.emoticon,r.chosen_order) for r in f.reactions.results])
        sib=[(x.id,x.grouped_id,bool(x.photo),bool(x.reactions)) for x in ms if x and x.grouped_id and x.grouped_id==ms[3].grouped_id]
        print(g,m,'grouped',ms[3].grouped_id,'photo',bool(ms[3].photo),sib)
    await c.disconnect()
asyncio.run(main())
