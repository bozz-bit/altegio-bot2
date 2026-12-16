import asyncio,sys
sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
import mknext2
sys.argv=['x','go']
async def main():
    await mknext2.put(1304220,679994634,'Комплекс 2','2027-01-12T10:00:00','ост 4/7',True)
    await mknext2.put(1345874,684497595,'Комплекс 1','2027-01-13T11:00:00','ост 1/3, долг 19100',True)
    await mknext2.put(1345570,688245467,'Комплекс 6','2027-01-05T13:00:00','пред 400000',True)
asyncio.run(main())
