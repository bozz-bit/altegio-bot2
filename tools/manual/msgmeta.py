import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    g=int(sys.argv[1]); a,b=int(sys.argv[2]),int(sys.argv[3])
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for m in await c.get_messages(g,ids=list(range(a,b+1))):
        if m: print(m.id,m.date.astimezone().strftime('%d.%m %H:%M'),m.sender_id,'PHOTO' if m.photo else '',m.grouped_id or '',repr((m.message or '')[:50]),'reply',m.reply_to_msg_id if m.reply_to else '')
    await c.disconnect()
asyncio.run(main())
