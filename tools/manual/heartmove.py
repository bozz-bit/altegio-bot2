import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient, functions, types
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
OLD=-1002544560763; NEW=-1002263722109
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False,flood_sleep_threshold=400)
    await c.connect()
    for m in (37761,37913,37839,37923,37933,37953,37955):
        await c(functions.messages.SendReactionRequest(peer=OLD,msg_id=m,reaction=[])); await asyncio.sleep(4)
    for m in (14006,14007,14009,14012,14013,14016):
        await c(functions.messages.SendReactionRequest(peer=NEW,msg_id=m,reaction=[types.ReactionEmoji(emoticon='❤')])); await asyncio.sleep(4)
    def mine(x): return x and x.reactions and any(r.chosen_order is not None for r in x.reactions.results)
    old=await c.get_messages(OLD,ids=[37761,37913,37839,37923,37933,37953,37955])
    print('old still mine',[x.id for x in old if mine(x)])
    for m in (14006,14007,14009,14012,14013,14016):
        ms=await c.get_messages(NEW,ids=list(range(m-3,m+1)))
        x=ms[-1]; grp=[y for y in ms if y and x.grouped_id and y.grouped_id==x.grouped_id]
        target=grp[0] if grp else x
        print(m,'heart on',target.id,mine(target))
    await c.disconnect()
asyncio.run(main())
