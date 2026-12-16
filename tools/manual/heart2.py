import asyncio,os,sys,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient, functions, types, errors
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
pairs=[tuple(map(int,p.split(':'))) for p in sys.argv[1:]]
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False,flood_sleep_threshold=0)
    await c.connect(); ok=0
    for g,m in pairs:
        for _ in range(3):
            try:
                await c(functions.messages.SendReactionRequest(peer=g,msg_id=m,reaction=[types.ReactionEmoji(emoticon='❤')])); ok+=1; break
            except errors.FloodWaitError as e:
                print('wait',e.seconds,flush=True); await asyncio.sleep(e.seconds+3)
            except Exception as e: print('ERR',g,m,repr(e)[:100]); break
        await asyncio.sleep(6)
    print('reacted',ok,'of',len(pairs))
    m=await c.get_messages(-1003625674864,ids=7271); print('7271:',m and (m.message or '')[:80])
    await c.disconnect()
asyncio.run(main())
