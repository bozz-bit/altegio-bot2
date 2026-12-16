import asyncio,sys
sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
import mknext2
sys.argv=['x','go']
async def main():
    await mknext2.put(1323705,688473358,'Комплекс 1','2027-01-18T11:00:00','ост 2/5, долга нет',True)
    await mknext2.put(1323705,688351690,'Комплекс 2','2027-01-06T13:00:00','пред 700000 на аб 2/7 4029480; долг 50000 (предоплата админу без серт.)',True)
    await mknext2.put(1323705,688256279,'Комплекс 1','2027-01-03T15:00:00','обещала занести залог',True)
asyncio.run(main())
