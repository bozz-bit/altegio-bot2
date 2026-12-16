"""Настройка групп и личная очередь. Никаких команд из групп не выполняет."""
import asyncio
import json
import time
from datetime import datetime

from aiogram import F
from aiogram.filters import Command
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from report_watch import ROOT, ReportInbox
from clarification_menu import pending_page

WATCH='👀 Группы Telegram'
INBOX='📥 Входящие отчёты'


def folder_catalog():
    path=ROOT/'data/telegram_folder.json'
    if not path.is_file():
        return {}
    rows=json.loads(path.read_text(encoding='utf-8'))['groups']
    return {row['id']:row['title'] for row in rows}


def source_report(body,source_date,tz):
    from report_parser import explicit_report_date
    if explicit_report_date([{'role':'user','content':body}]) is not None:
        return body
    from closing_policy import report_send_day
    day=report_send_day(source_date,tz)
    return body+f'\nДата визита: {day:%d.%m.%Y}'


def register_watch(dp,get_store,allowed,locations,short_title,locks,local_day,tz,handle_report,get_auto=lambda:None):
    def permitted(message,user):
        return message.chat.type=='private' and message.chat.id==user.id and allowed(user)

    async def menu(m,owner,page=0):
        catalog=folder_catalog()
        scope=ReportInbox(get_store().db)
        catalog={key:title for key,title in catalog.items() if scope.in_scope(owner,key)}
        if not catalog:
            await m.answer('Сначала подключите личный Telegram через локальную форму на компьютере. Затем здесь появятся группы из папки «МЫ».')
            return
        inbox=ReportInbox(get_store().db)
        configured={r[0]:r[1:] for r in inbox.db.execute('SELECT group_id,location,enabled FROM watch_groups WHERE owner=?',(owner,))}
        enabled=inbox.db.execute('SELECT enabled FROM watch_settings WHERE owner=?',(owner,)).fetchone()
        rows=[]
        groups=list(sorted(catalog.items(),key=lambda x:x[1].casefold()))
        pages=max(1,(len(groups)+14)//15)
        page=max(0,min(page,pages-1))
        for key,title in groups[page*15:(page+1)*15]:
            binding=configured.get(key)
            label=(f'{title} → {short_title(binding[0])}' if binding and binding[1] and binding[0] in locations else title)
            rows.append([Button(text=label[:60],callback_data=f'watch:group:{key}')])
        if pages>1:
            rows.append([Button(text='←',callback_data=f'watch:groups:{max(0,page-1)}'),Button(text=f'{page+1}/{pages}',callback_data=f'watch:groups:{min(pages-1,page+1)}')])
        rows.append([Button(text='▶ Включить',callback_data='watch:on'),Button(text='⏸ Выключить',callback_data='watch:off')])
        rows.append([Button(text=INBOX,callback_data='watch:inbox')])
        state='включено' if enabled and enabled[0] else 'выключено'
        auto=get_auto()
        closing='Проверенные отчёты закрываются автоматически; спорные ждут вашего ответа.' if auto and auto.enabled(owner) else 'Изменения Altegio — после вашего подтверждения.'
        await m.answer(f'Наблюдение {state}. Выберите группу и укажите её филиал. Затем нажмите «Включить».\nПри первом включении старые сообщения пропускаются. {closing}',reply_markup=Markup(inline_keyboard=rows))

    async def inbox_menu(m,owner,page=0,*,blocked=False,edit=False):
        auto=get_auto()
        if auto and owner in auto.owners and (auto.enabled(owner) or get_store().db.execute('SELECT 1 FROM auto_cases WHERE owner=? AND chat=?',(owner,owner)).fetchone()):
            if auto.enabled(owner):
                auto.queue.import_reports(tz,auto.owners)
            scope='owner=? AND chat=? AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=auto_cases.owner AND i.location=auto_cases.location)'
            db=get_store().db
            counts=dict(db.execute('SELECT state,COUNT(*) FROM auto_cases WHERE '+scope+' GROUP BY state',(owner,owner)).fetchall())
            current=auto.queue.days.current(owner)
            day_counts=dict(db.execute('SELECT state,COUNT(*) FROM auto_cases WHERE '+scope+' AND day=? GROUP BY state',(owner,owner,current)).fetchall()) if current else counts
            text,keyboard=pending_page(auto.queue,owner,page,blocked=blocked)
            state='включено' if auto.enabled(owner) else 'приостановлено'
            active=sum(day_counts.get(s,0) for s in ('reading','executing'))
            header=f'Автозакрытие {state}.\nГотово отчётов: {day_counts.get("done",0)}.\nВ очереди: {day_counts.get("queued",0)}. Выполняются сейчас: {active}.'
            if current:
                later=db.execute('SELECT COUNT(*) FROM auto_cases WHERE '+scope+" AND day>? AND state='queued'",(owner,owner,current)).fetchone()[0]
                header=f'Текущая дата: {datetime.fromisoformat(current):%d.%m.%Y}.\n'+header
                if later:header+=f'\nНа следующие даты в очереди: {later}.'
            else:
                header='Статистика по всем датам.\n'+header
            text=header+'\n\n'+text
            if counts.get('archived'):
                text+=f'\nВ архиве незавершённых (все даты): {counts["archived"]}. Восстановить: /restore_inbox. Архив не закрывает визиты и не завершает дату.'
            new_count=get_store().db.execute("SELECT COUNT(*) FROM watch_reports WHERE owner=? AND state='queued'",(owner,)).fetchone()[0]
            if new_count:
                keyboard.inline_keyboard.append([Button(text=f'Новые отчёты: {new_count}',callback_data='watch:new')])
            if current:
                keyboard.inline_keyboard.append([Button(text=f'🗑 Удалить отчёты за {datetime.fromisoformat(current):%d.%m.%Y}',callback_data=f'watch:delask:{current}')])
                past=auto.queue.days_before(owner,local_day())
                if len(past)>1:
                    keyboard.inline_keyboard.append([Button(text=f'🗑 Удалить все даты до сегодня ({len(past)})',callback_data='watch:delask:past')])
            if edit:
                try:
                    await m.edit_text(text,reply_markup=keyboard)
                except TelegramBadRequest as exc:
                    if 'message is not modified' not in exc.message:
                        raise
            else:
                await m.answer(text,reply_markup=keyboard)
            return
        await manual_inbox_menu(m,owner)

    async def manual_inbox_menu(m,owner):
        rows=ReportInbox(get_store().db).queued(owner)
        if not rows:
            await m.answer('Новых отчётов в очереди пока нет.')
            return
        for key,location,body,source_date in rows:
            await m.answer(f'{short_title(location)}\n{body[:2200]}',reply_markup=Markup(inline_keyboard=[[
                Button(text='Разобрать отчёт',callback_data=f'watch:open:{key}'),
                Button(text='Пропустить',callback_data=f'watch:skip:{key}')]]))

    @dp.message(Command('watch'))
    @dp.message(F.text==WATCH)
    async def watch_command(m):
        if permitted(m,m.from_user):
            await menu(m,m.from_user.id)

    @dp.message(Command('inbox'))
    @dp.message(F.text==INBOX)
    async def inbox_command(m):
        if permitted(m,m.from_user):
            await inbox_menu(m,m.from_user.id)

    @dp.callback_query(F.data.startswith('watch:'))
    async def watch_callback(c):
        if c.message is None or not permitted(c.message,c.from_user):
            await c.answer('Действие доступно только в вашем личном чате с ботом.',show_alert=True)
            return
        await c.answer()
        owner=c.from_user.id
        inbox=ReportInbox(get_store().db)
        parts=c.data.split(':')
        action=parts[1]
        if action=='inbox':
            await inbox_menu(c.message,owner)
        elif action in ('pending','blocked'):
            try:
                page=int(parts[2])
            except (ValueError,IndexError):
                await c.message.answer('Обновите список входящих отчётов.')
                return
            await inbox_menu(c.message,owner,page,blocked=action=='blocked',edit=True)
        elif action=='case':
            try:
                key=int(parts[2])
            except (ValueError,IndexError):
                await c.message.answer('Обновите список входящих отчётов.')
                return
            auto=get_auto()
            if auto:
                await auto.show_question(owner,c.message.chat.id,key)
            else:
                await c.message.answer('Откройте входящие отчёты заново.')
        elif action=='new':
            await manual_inbox_menu(c.message,owner)
        elif action in ('delask','delyes'):
            auto=get_auto()
            if not auto or owner not in auto.owners:
                await c.message.answer('Автозакрытие недоступно.')
                return
            target=parts[2] if len(parts)>2 else ''
            if target=='past':
                days=auto.queue.days_before(owner,local_day())
            else:
                try:
                    days=[datetime.strptime(target,'%Y-%m-%d').date().isoformat()]
                except ValueError:
                    await c.message.answer('Обновите список входящих отчётов.')
                    return
            if action=='delask':
                cases,new_reports=auto.queue.day_summary(owner,days)
                if not (cases or new_reports):
                    await c.message.answer('За эту дату отчётов уже нет.')
                    await inbox_menu(c.message,owner)
                    return
                names=', '.join(f'{datetime.fromisoformat(d):%d.%m.%Y}' for d in days)
                await c.message.answer(
                    f'Удалить НАВСЕГДА отчёты за {names}?\nОтчётов: {cases}, новых сообщений групп: {new_reports}.\n\n'
                    'Это не архив: /restore_inbox их не вернёт. Визиты и оплаты в Altegio не меняются, журнал выполненных операций сохраняется. '
                    'После удаления бот перейдёт к следующей дате.',
                    reply_markup=Markup(inline_keyboard=[
                        [Button(text='🗑 Да, удалить',callback_data=f'watch:delyes:{target}')],
                        [Button(text='Отмена',callback_data='watch:inbox')]]))
                return
            try:
                cases,new_reports=auto.queue.delete_days(owner,days)
            except ValueError as exc:
                await c.message.answer(str(exc))
                return
            hint='' if auto.enabled(owner) else '\nАвтозакрытие приостановлено: включите его командой /auto on.'
            await c.message.answer(f'Удалено отчётов: {cases}, сообщений групп: {new_reports}.'+hint)
            await inbox_menu(c.message,owner)
        elif action=='groups':
            await menu(c.message,owner,int(parts[2]))
        elif action in ('on','off'):
            if action=='on' and not inbox.db.execute('SELECT 1 FROM watch_groups WHERE owner=? AND enabled=1',(owner,)).fetchone():
                await c.message.answer('Сначала выберите хотя бы одну группу и её филиал.')
                return
            inbox.enable(owner,action=='on')
            await c.message.answer('Чтение новых отчётов включено. Первый проход установит начало наблюдения.' if action=='on' else 'Чтение групп выключено.')
        elif action=='group':
            group=int(parts[2])
            title=folder_catalog().get(group)
            if title is None:
                await c.message.answer('Группа отсутствует в последней проверенной папке «МЫ».')
                return
            buttons=[[Button(text=short_title(location),callback_data=f'watch:bind:{group}:{location}')] for location in locations]
            await c.message.answer(f'Какой филиал относится к группе «{title}»?',reply_markup=Markup(inline_keyboard=buttons))
        elif action=='bind':
            group,location=int(parts[2]),int(parts[3])
            title=folder_catalog().get(group)
            if title is None or location not in locations:
                await c.message.answer('Группа или филиал недоступны. Откройте настройку заново.')
                return
            try:
                inbox.bind(owner,group,title,location)
            except ValueError as exc:
                await c.message.answer(str(exc))
                return
            await c.message.answer(f'Сохранено: {title} → {short_title(location)}. Новая привязка начнёт читать только новые сообщения.')
        elif action=='skip':
            auto=get_auto()
            if auto and auto.enabled(owner):
                await c.message.answer('Включено автозакрытие. Состояние отчёта смотрите во «Входящих отчётах».')
                return
            inbox.dismiss(owner,int(parts[2]))
            await c.message.edit_reply_markup(reply_markup=None)
        elif action=='open':
            auto=get_auto()
            if auto and auto.enabled(owner):
                await inbox_menu(c.message,owner)
                return
            store=get_store()
            async with locks.setdefault((owner,c.message.chat.id),asyncio.Lock()):
                active=store.db.execute("SELECT 1 FROM plans WHERE owner=? AND chat=? AND state='pending' AND expires>?",(owner,owner,time.time())).fetchone()
                draft=store.db.execute('SELECT 1 FROM drafts WHERE owner=? AND chat=? AND expires>? AND day=?',(owner,owner,time.time(),local_day().isoformat())).fetchone()
                if active or draft:
                    await c.message.answer('Сначала завершите текущий отчёт или нажмите «Новый отчёт». Этот входящий отчёт остаётся в очереди.')
                    return
                row=inbox.open(owner,int(parts[2]))
                if row is None:
                    await c.message.answer('Отчёт уже открыли или пропустили.')
                    return
                location,body,source_date=row
                if location not in locations:
                    await c.message.answer('Филиал больше недоступен. Проверьте привязку группы.')
                    return
                store.set_location(owner,owner,location)
                store.clear_selected_appointment(owner,owner)
                await c.message.edit_reply_markup(reply_markup=None)
                message=c.message.model_copy(update={'from_user':c.from_user,'text':source_report(body,source_date,tz)})
                await handle_report(message)
    return {'callback':watch_callback,'menu':watch_command,'inbox':inbox_command}
