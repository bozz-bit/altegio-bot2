import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
from altegio import Altegio
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
K=('фуркат','furkat','чиланзар','chilanzar','шахрисабз','улугбек','ulugbek','самарканд','сам ','айбек','минор','сергели')
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    async for d in c.iter_dialogs():
        n=(d.name or '').lower()
        if any(k in n for k in K): print('TG',d.id,d.name,d.date)
    await c.disconnect()
    a=Altegio(location_id=1309808)
    for x in (await a._request("GET","/companies",params={"my":1,"count":300}))['data']:
        if any(k in x['title'].lower() for k in K): print('ALT',x['id'],x['title'])
asyncio.run(main())
