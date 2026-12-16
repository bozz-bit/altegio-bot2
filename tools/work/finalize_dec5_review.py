import asyncio,json,os,sys
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from storage import Store
from auto_closing import AutoQueue
from report_watch import ReportInbox,report_candidate,scan_once
from telethon import TelegramClient

QUESTIONS={
125:'Саида, 10:00: в отчёте «Комплекс 1», а в записи Altegio — «Комплекс 2». Какой комплекс выполнен? В Altegio есть сертификат 200 000, действующий абонемент не найден; сегодняшняя оплата в отчёте не указана.',
132:'Турдибоева Шахзода: визит и 50 000 наличными за бритьё уже проведены. В отчёте 4/5 + 1 бонусный, но в Altegio остался один сеанс. Нужно сверить историю использованных сеансов и бонус. Повторная оплата и списание не выполнялись.',
135:'Ульфатхон: в отчёте ноги и руки полностью, в записи акция «Подмышки + Бикини + Голени». Какая услуга выполнена и каким способом получены 521 000? Для следующей записи в отчёте запрошены 2 часа, это нужно сохранить.',
136:'Феруза, Карши, 13:00: 615 000 за абонемент получили наличными или переводом?',
140:'Мохларойим: проверка документа покупки действующего абонемента остановлена ответом Altegio 403 (нет доступа). До проверки принадлежности и долга доплата 1 524 000 и списание не проводились. Нужно восстановить доступ к документу; сумму повторно уточнять не требуется.',
142:'Тожидинов Иброхим: в отчёте четвёртый сеанс Комплекса 3 из пяти, а в Altegio осталось три сеанса до текущего списания. Также в записи мужская услуга N3, а абонемент — Комплекс 3. Нужно сверить подходящий абонемент и фактически использованные сеансы.',
143:'Тургунбойева Мохира: каким способом получены сегодняшние 450 000? Где учтены ранее оплаченные администратору 30 000? В отчёте 250 000 за услугу минус 30 000 и 230 000 предоплаты. Новый абонемент при такой предоплате пока не открываем: не оплачена треть стоимости.',
144:'Ноила Турсунбаева: долг выбранного абонемента в Altegio 2 440 000. После перевода 940 000 останется 1 500 000, а в отчёте 300 000. Чем объясняется разница 1 200 000? Найденные сертификаты без указания, какие списывать, не использованы.',
145:'Алимова Феруза: предоплата 1 035 000 в комментарии соответствует трём отдельным сертификатам 1 000 000, 30 000 и 5 000. Для покупки внутри визита требуется поддержка нескольких сертификатов и проверка малой суммы; текущий сценарий одного сертификата неприменим. Наличные 1 200 000 указаны в отчёте, повторно способ оплаты уточнять не требуется. Операции не проводились.',
150:'Фарангиз: в отчёте визит 16:00 и акция 171 000, а найденная запись в Altegio на 15:30 за 250 000. Это её визит и какая цена верна? Последнее указание о следующей дате — перенос на 05.01.2027 в 16:00.',
151:'Сохибжамал: в отчёте последний, пятый сеанс Зоны M, а в Altegio до списания осталось два сеанса. Какой сеанс фактически проводим? Деньги и остаток не изменены.',
152:'Малика Арипова: в отчёте время 10:00, а подходящая запись в Altegio на 13:45. Использовать запись на 13:45 за 05.12?',
155:'Гули: в отчёте просят оплатить услугу 332 000 предоплатой другого клиента — Шахло. Подтверждаете использование средств Шахло и какую именно её карточку клиента использовать? Средства другого клиента пока не списывались.',
160:'Дехканов Тоштемир: в отчёте «оплата админам 332 000», но в визите оплаты нет, а доступный сертификат только 29 000. Где учтены 332 000: дата и способ оплаты? Повторно деньги не принимались.',
161:'Обитхонова Розия: в отчёте 13:30, но в это время в Altegio записана Муаззам Мамаджанова. Уточните, какая запись принадлежит Розии; чужой визит не изменён.'
}

async def main():
 s=Store(str(ROOT/'repo/data/bot.sqlite3'));q=AutoQueue(s.db)
 assert not s.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone()
 with s.db:
  for key in (128,131,156):
   c=q.case(key)
   if not c:continue
   assert c['state']=='queued' and not c['appointment'] and not report_candidate(c['next_text'])
   s.db.execute('DELETE FROM auto_question_messages WHERE case_id=?',(key,))
   s.db.execute('DELETE FROM auto_reply_selection WHERE case_id=?',(key,))
   s.db.execute('DELETE FROM auto_cases WHERE id=?',(key,))
   s.db.execute('DELETE FROM watch_reports WHERE id=?',(c['watch_id'],))
 for key,question in QUESTIONS.items():
  c=q.case(key);assert c['state']=='queued' and c['day']=='2026-12-05'
  history=json.loads(c['history'])
  history += [{'role':'user','content':c['next_text']},{'role':'assistant','content':question}]
  q.update(key,state='blocked' if key in (132,140,145) else 'needs_answer',question=question,history=json.dumps(history,ensure_ascii=False),notified=0)
 print('SAVED_HOLDS',len(QUESTIONS),flush=True)
 owner=int(os.getenv('TELEGRAM_REPORT_OWNER_ID') or os.environ['ALLOWED_USER_IDS'].split(',')[0])
 before={r[0] for r in s.db.execute('SELECT id FROM auto_cases')}
 client=TelegramClient(str(ROOT/'repo/data/telegram-user'),int(os.environ['TELEGRAM_API_ID']),os.environ['TELEGRAM_API_HASH'],receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,device_model='Asus VivoBook S 15',app_version='15')
 try:
  await asyncio.wait_for(client.connect(),20)
  assert await client.is_user_authorized()
  await asyncio.wait_for(scan_once(client,ReportInbox(s.db),os.getenv('TELEGRAM_REPORT_FOLDER','МЫ'),{owner},{}),90)
  q.import_reports(ZoneInfo('Asia/Qyzylorda'),{owner})
  fresh=[q.case(r[0]) for r in s.db.execute("SELECT id FROM auto_cases WHERE day='2026-12-05' AND state NOT IN ('done','archived')") if r[0] not in before]
  (ROOT/'work/dec5-latest-reports.json').write_text(json.dumps(fresh,ensure_ascii=False,indent=2),encoding='utf-8')
  print('NEW_REPORTS',json.dumps(fresh,ensure_ascii=False),flush=True)
 except Exception as e: print('SCAN_FAILED',type(e).__name__,str(e)[:300],flush=True)
 finally:
  await client.disconnect();s.close()

if __name__=='__main__':asyncio.run(main())
