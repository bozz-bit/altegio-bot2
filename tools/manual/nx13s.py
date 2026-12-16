# Самарканд 1 13.12: next visits for Лиана/Ева (10.01, back to back) and Насиба (09.01 with Сабина: Мастона is off).
import asyncio,sys
sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
import mknext2
go='go' in sys.argv
async def main():
    sys.argv=['x','go' if go else 'dry']
    await mknext2.put(1270080,688216319,'Комплекс 5','2027-01-10T09:00:00','ост 3/5',go)
    await mknext2.put(1270080,688220867,'Комплекс 5','2027-01-10T10:10:00','ост 3/5',go)
    sys.argv=['x','dry','2810232']
    await mknext2.put(1270080,688139493,'Комплекс 1','2027-01-09T09:00:00','ост 3/5',go)
asyncio.run(main())
