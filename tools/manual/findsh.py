import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    async for d in c.iter_dialogs():
        n=(d.name or '').lower()
        if 'шахр' in n or 'shahr' in n or 'шаҳр' in n: print(d.id,d.name,d.date)
    await c.disconnect()
asyncio.run(main())
