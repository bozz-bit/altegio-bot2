import json,sys
S=sys.argv[1]; sys.path.insert(0,S+'/pylib'); sys.path.insert(0,'.')
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from locations import short_title, LOCATIONS
NAMES={1095098:'Фуркат',1188295:'Айбек-Шахрисабз',1270080:'Самарканд 1',1285968:'Мирзо',1285969:'1285969',1313023:'Минор',1313025:'Самарканд 3',1344725:'Чиланзар',1349845:'Сергели'}
KZ={759379,862320,931882,960963}
def nm(l): return NAMES.get(l) or (short_title(l) if l in LOCATIONS else str(l))
H=['Кол-во клиентов','Выручка','Предоплат от 200 000 (кол-во)','Сумма всех предоплат','Открыто абонементов','Оплачено при открытии АБ','Перезаписано']
def agg(rows,new):
    rs=[r for r in rows if r['new']==new]
    abs_=[r for r in rs if r['ab_n'] and (new or not r['ab_cert'])]
    return [len(rs),sum(r['money'] for r in rs),sum(1 for r in rs if r['prep']>=200000),sum(r['prep'] for r in rs),
            sum(r['ab_n'] for r in abs_),sum(r['ab_paid'] for r in abs_),sum(1 for r in rs if r['reb'])]
wb=Workbook(); wb.remove(wb.active)
bold=Font(bold=True); thin=Side(style='thin',color='999999'); bd=Border(left=thin,right=thin,top=thin,bottom=thin)
fillN=PatternFill('solid',fgColor='E2EFDA'); fillR=PatternFill('solid',fgColor='DDEBF7'); fillT=PatternFill('solid',fgColor='F2F2F2')
det=[]
DAYS=[int(x) for x in sys.argv[2:]] or [12,13,14]
for d in DAYS:
    res=json.load(open(f'{S}/st{d}.json',encoding='utf-8'))
    # Owner 15.12.2026: a prepayment below 10 000 is not a prepayment.
    for _,rows in res:
        for r in (rows if isinstance(rows,list) else []):
            if r['prep']<10000:r['prep']=0
    ws=wb.create_sheet(f'{d}.12.2026')
    ws.cell(1,1,'Филиал').font=bold
    ws.merge_cells(start_row=1,start_column=2,end_row=1,end_column=8); c=ws.cell(1,2,'НОВЫЕ КЛИЕНТЫ (визит по акции)'); c.font=bold; c.fill=fillN; c.alignment=Alignment(horizontal='center')
    ws.merge_cells(start_row=1,start_column=9,end_row=1,end_column=15); c=ws.cell(1,9,'ПОВТОРНЫЕ КЛИЕНТЫ'); c.font=bold; c.fill=fillR; c.alignment=Alignment(horizontal='center')
    for i,h in enumerate(H*2):
        c=ws.cell(2,2+i,h); c.font=bold; c.alignment=Alignment(wrap_text=True,vertical='top'); c.fill=fillN if i<7 else fillR
    row=3; tot=[0]*14
    for loc,rows in sorted(res,key=lambda x:nm(x[0])):
        if loc in KZ or isinstance(rows,str) or not rows: continue
        vals=agg(rows,True)+agg(rows,False); tot=[a+b for a,b in zip(tot,vals)]
        ws.cell(row,1,nm(loc))
        for i,v in enumerate(vals): ws.cell(row,2+i,v)
        row+=1
        for r in rows: det.append([f'{d}.12',nm(loc),r['time'],r['name'],'новый' if r['new'] else 'повторный',r['money'],r['prep'],r['ab_n'],r['ab_paid'],'да' if r['ab_cert'] else '', 'да' if r['reb'] else 'нет','; '.join(' '.join(str(x) for x in i) for i in r['info'])])
    ws.cell(row,1,'ИТОГО').font=bold
    for i,v in enumerate(tot): c=ws.cell(row,2+i,v); c.font=bold
    for rr in ws.iter_rows(min_row=1,max_row=row,max_col=15):
        for c in rr:
            c.border=bd
            if isinstance(c.value,int) and c.row>2: c.number_format='#,##0'
    for c in ws[row]: c.fill=fillT
    ws.column_dimensions['A'].width=22
    for i in range(2,16): ws.column_dimensions[get_column_letter(i)].width=14
    ws.row_dimensions[2].height=48; ws.freeze_panes='B3'
ws=wb.create_sheet('Детали по клиентам')
hd=['День','Филиал','Время','Клиент','Тип','Выручка (деньги)','Предоплата (сертификаты)','Открыто АБ','Оплачено при открытии АБ','АБ с сертификатом','Перезаписан','Состав']
for i,h in enumerate(hd): ws.cell(1,1+i,h).font=bold
for j,r in enumerate(det):
    for i,v in enumerate(r):
        c=ws.cell(2+j,1+i,v)
        if isinstance(v,int): c.number_format='#,##0'
for i,w in enumerate([8,20,7,22,10,14,14,10,14,10,11,60]): ws.column_dimensions[get_column_letter(i+1)].width=w
ws.freeze_panes='A2'
ws=wb.create_sheet('Как считалось')
for i,t in enumerate(['Данные из Altegio, только визиты со статусом «пришла»; Казахстан не включён.',
 'Новый клиент = в визите стоит услуга «Акция…». Повторный = все остальные пришедшие.',
 'Выручка = все деньги (наличные, перевод, QR), принятые в документе визита: услуги, предоплаты, оплата абонементов. Оплата сертификатом не считается — это деньги прошлых дней.',
 'Предоплата = сертификат (залог), проданный в визите; сумма = деньги, заплаченные за него. Кол-во «от 200 000» — клиентки, внёсшие предоплату ≥ 200 000. Остаток меньше 10 000 предоплатой не считается.',
 'Открыто абонементов = абонементы, проданные в этот визит. Для повторных — только те, где не использовался сертификат предоплаты.',
 'Оплачено при открытии АБ = цена абонемента минус остаток долга сразу после открытия (включая списанные сертификаты предоплаты).',
 'Перезаписан = у клиентки есть запись на любой следующий день после визита.',
 'Не попали: долги по абонементам, оплаченные в документе покупки абонемента (а не в визите), и визиты, не закрытые на момент подсчёта (оставленные админам).']):
    ws.cell(1+i,1,t)
ws.column_dimensions['A'].width=140
import os; out=os.getenv('STATS_OUT') or f'C:/Users/balnu/OneDrive/Desktop/Статистика {DAYS[0]}-{DAYS[-1]}.12.2026.xlsx'; wb.save(out); print(out)
