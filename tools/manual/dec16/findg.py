import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
from altegio import Altegio
K=('фуркат','furkat','чиланзар','chilanzar','шахрисабз','shahrisabz','улугбек','ulugbek','самарканд','samarkand','рудаки','хусейн','темур','temur','сергели','sergeli')
async def main():
    c=TelegramClient('data/telegram-user',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    async for d in c.iter_dialogs():
        n=(d.name or '').lower()
        if any(k in n for k in K): print('TG',d.id,d.name,d.date)
    await c.disconnect()
    a=Altegio(location_id=1309808)
    for x in (await a._request("GET","/companies",params={"my":1,"count":300}))['data']:
        print('ALT',x['id'],x['title'])
asyncio.run(main())
