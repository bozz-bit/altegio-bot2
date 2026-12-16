import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient, functions
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for g,m in [(-1002463366233,14019),(-1003842172887,3406),(-1003004199444,7477)]:
        msg=await c.get_messages(g,ids=m); print(g,m,msg.reactions)
        full=await c(functions.channels.GetFullChannelRequest(g)); print('  avail',full.full_chat.available_reactions, getattr(full.full_chat,'reactions_limit',None))
    await c.disconnect()
asyncio.run(main())
