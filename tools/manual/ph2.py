import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    g=int(sys.argv[1]); ids=list(map(int,sys.argv[2:]))
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for m in await c.get_messages(g,ids=ids):
        if m and m.photo:
            f=S+f'photos/g{m.id}.jpg'; await c.download_media(m,file=f); print(m.id,f)
        elif m: print(m.id,'no photo',repr((m.message or '')[:40]))
    await c.disconnect()
asyncio.run(main())
