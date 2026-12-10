"""Локальный вход Telegram: секреты вводятся пользователем только в форму localhost."""
import argparse
import asyncio
import html
import io
import json
import os
from pathlib import Path
import re
import secrets
import time

from aiohttp import web
from dotenv import load_dotenv, set_key

from telegram_account import folder_groups
from report_watch import save_folder

ROOT=Path(__file__).resolve().parent


class TelegramSetup:
    def __init__(self,state_path):
        self.state_path=state_path
        self.secret=secrets.token_urlsafe(32)
        self.stage='credentials'
        self.client=None
        self.phone=None
        self.phone_code_hash=None
        self.api_id=None
        self.api_hash=None
        self.attempts=0
        self.lock=asyncio.Lock()
        self.deadline=time.time()+30*60
        self.url=None
        self.qr_task=None
        self.qr_svg=None
        self.qr_version=0
        self.notice=''
        self.saved_api_id=os.environ.get('TELEGRAM_API_ID','').strip()
        self.saved_api_hash=os.environ.get('TELEGRAM_API_HASH','').strip()

    def status(self):
        self.state_path.parent.mkdir(parents=True,exist_ok=True)
        self.state_path.write_text(json.dumps({'status':self.stage,'url':self.url}),encoding='utf-8')

    def page(self,error=''):
        secret=html.escape(self.secret,quote=True)
        if self.stage=='connected':
            content='<h1>Telegram подключён</h1><p>Сеанс сохранён на этом компьютере. Вернитесь в чат и напишите «готово».</p><p>Чтение групп включается отдельно в боте.</p>'
        else:
            saved=bool(self.saved_api_id and self.saved_api_hash)
            fields={
              'credentials':'<p>Данные приложения Telegram (api_id и api_hash) уже сохранены в настройках бота. Для QR-кода больше ничего вводить не нужно.</p><label>Номер Telegram — только для входа по коду<input name="phone" type="tel" placeholder="+998…"></label>' if saved else '<label>api_id<input name="api_id" inputmode="numeric" required></label><label>api_hash<input name="api_hash" type="password" required></label><p>Для QR-кода номер телефона не нужен.</p><label>Номер Telegram — только для входа по коду<input name="phone" type="tel" placeholder="+998…"></label>',
              'code':'<label>Код входа из Telegram<input name="login_code" type="password" autocomplete="one-time-code" required></label><button name="method" value="qr" formnovalidate>Код не приходит — войти по QR</button>',
              'password':'<label>Пароль двухэтапной проверки Telegram<input name="password" type="password" required></label>',
              'qr':f'<p>На телефоне откройте Telegram → Настройки → Устройства → Подключить устройство. Отсканируйте QR-код ниже и подтвердите вход в аккаунт, из которого нужно читать папку «МЫ».</p>'+ (f'<img src="/qr.svg?session={secret}&amp;v={self.qr_version}" alt="QR-код входа в Telegram" width="280" height="280">' if self.qr_svg else '<p>Готовлю QR-код…</p>')+'<p>Код и страница обновляются автоматически. Сообщение с кодом входа не требуется.</p>',
              'qr_error':'<p>Не удалось завершить вход по QR. Можно повторить попытку кнопкой ниже.</p><button name="method" value="qr">Получить QR-код</button>',
              'folder':'<p>Вход выполнен. Проверьте, что в Telegram есть папка «МЫ» с явно добавленными группами.</p>'}[self.stage]
            buttons='<button name="method" value="qr">Войти по QR-коду</button> <button name="method" value="code">Получить код</button>' if self.stage=='credentials' else ('<button>Продолжить</button>' if self.stage not in ('qr','qr_error') else '')
            content=f'<h1>Подключение Telegram</h1><p>Локальная форма для аккаунта, из которого будут читаться группы папки «МЫ».</p><p>Код входа и пароль не сохраняются. Telegram покажет новый сеанс в «Устройствах».</p><p class="error">{html.escape(error or self.notice)}</p><form method="post" action="/connect" autocomplete="off"><input type="hidden" name="session" value="{secret}">{fields}{buttons}</form>'
        if self.stage=='qr':
            content=f'<meta http-equiv="refresh" content="3;url=/?session={secret}">'+content
        return '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Telegram — подключение</title><style>body{font:17px system-ui;background:#f3f5f9;color:#172033;padding:28px}main{max-width:600px;margin:auto;background:white;padding:30px;border-radius:16px}label{display:block;margin:18px 0}input{display:block;width:100%;box-sizing:border-box;padding:12px;margin-top:6px;font:inherit}button{padding:13px 20px;background:#3156d3;color:white;border:0;border-radius:8px;font:inherit}.error{color:#a21d24}</style><main>'+content+'</main></html>'

    async def finish(self):
        if getattr(await self.client.get_me(),'bot',True):
            raise ValueError('Требуется личный аккаунт Telegram.')
        name=os.getenv('TELEGRAM_REPORT_FOLDER','МЫ')
        key,groups=await folder_groups(self.client,name)
        save_folder(key,name,groups)
        for key,value in [('TELEGRAM_API_ID',str(self.api_id)),('TELEGRAM_API_HASH',self.api_hash)]:
            set_key(str(ROOT/'.env'),key,value)
        self.phone=self.phone_code_hash=None
        await self.client.disconnect()
        self.client=None
        self.stage='connected'

    async def begin_qr(self):
        from telethon import TelegramClient
        if self.qr_task and not self.qr_task.done():
            self.qr_task.cancel()
            await asyncio.gather(self.qr_task,return_exceptions=True)
        if self.client:
            await self.client.disconnect()
        # QR-авторизация требует UpdateLoginToken. Подписку выключаем сразу
        # после сканирования; читать группы при входе не начинаем.
        self.client=TelegramClient(str(ROOT/'data/telegram-user'),self.api_id,self.api_hash,
            receive_updates=True,request_retries=0,connection_retries=1,flood_sleep_threshold=0,
            device_model='Asus VivoBook S 15',app_version='15')
        await self.client.connect()
        if await self.client.is_user_authorized():
            await self.client.set_receive_updates(False)
            self.stage='folder'
            await self.finish()
            return
        self.qr_svg=None
        self.notice=''
        self.stage='qr'
        self.qr_task=asyncio.create_task(self.wait_for_qr())

    async def wait_for_qr(self):
        from telethon import errors
        import qrcode
        from qrcode.image.svg import SvgPathImage
        waiter=None
        try:
            while time.time()<self.deadline and self.stage=='qr':
                login=await self.client.qr_login()
                waiter=asyncio.create_task(login.wait())
                await asyncio.sleep(0)  # Обработчик уже ждёт до публикации QR.
                image=qrcode.make(login.url,image_factory=SvgPathImage,border=4)
                output=io.BytesIO()
                image.save(output)
                self.qr_svg=output.getvalue()
                self.qr_version+=1
                self.status()
                try:
                    await waiter
                except asyncio.TimeoutError:
                    self.qr_svg=None
                    continue
                except errors.SessionPasswordNeededError:
                    self.stage='password'
                    return
                self.qr_svg=None
                await self.client.set_receive_updates(False)
                self.stage='folder'
                await self.finish()
                return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.notice='QR-код не получен или вход не завершён. Проверьте подключение и повторите попытку.'
            if isinstance(exc,errors.FloodWaitError):
                self.notice='Telegram ограничил попытки входа. Подождите перед новым подключением.'
                self.deadline=0
            if self.stage!='folder':
                self.stage='qr_error'
        finally:
            if waiter and not waiter.done():
                waiter.cancel()
                await asyncio.gather(waiter,return_exceptions=True)
            self.qr_svg=None if self.stage!='qr' else self.qr_svg
            if self.client:
                await self.client.set_receive_updates(False)
            self.status()

    async def submit(self,data):
        from telethon import TelegramClient,errors
        if self.stage=='credentials':
            # Данные приложения уже есть в .env: пользователь их не вводит повторно.
            api_id=data.get('api_id','').strip() or self.saved_api_id
            api_hash=data.get('api_hash','').strip() or self.saved_api_hash
            phone=data.get('phone','').strip()
            use_qr=data.get('method')=='qr'
            if not api_id.isascii() or not api_id.isdigit() or int(api_id)<=0 or not re.fullmatch('[a-fA-F0-9]{32}',api_hash) or (not use_qr and not re.fullmatch(r'\+\d{8,15}',phone)):
                raise ValueError('Проверьте api_id, api_hash и номер с кодом страны.')
            self.api_id,self.api_hash,self.phone=int(api_id),api_hash,phone
            (ROOT/'data').mkdir(exist_ok=True)
            if use_qr:
                await self.begin_qr()
                return
            if self.client:
                await self.client.disconnect()
            self.client=TelegramClient(str(ROOT/'data/telegram-user'),self.api_id,self.api_hash,
                receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,
                device_model='Asus VivoBook S 15',app_version='15')
            await self.client.connect()
            if await self.client.is_user_authorized():
                self.stage='folder'
                await self.finish()
                return
            sent=await self.client.send_code_request(phone)
            self.phone_code_hash=sent.phone_code_hash
            self.stage='code'
        elif self.stage=='code':
            if data.get('method')=='qr':
                await self.begin_qr()
                return
            try:
                await self.client.sign_in(self.phone,data.get('login_code','').strip(),phone_code_hash=self.phone_code_hash)
                self.stage='folder'
                await self.finish()
            except errors.SessionPasswordNeededError:
                self.stage='password'
        elif self.stage=='password':
            await self.client.sign_in(password=data.get('password',''))
            self.stage='folder'
            await self.finish()
        elif self.stage=='folder':
            await self.finish()
        elif self.stage=='qr_error' and data.get('method')=='qr':
            await self.begin_qr()


async def create_app(setup):
    @web.middleware
    async def protect(request,handler):
        if request.host != setup.origin.removeprefix('http://') or time.time()>setup.deadline:
            raise web.HTTPForbidden(text='Откройте действующую ссылку из чата.')
        response=await handler(request)
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
            'X-Content-Type-Options':'nosniff'})
        return response
    app=web.Application(middlewares=[protect],client_max_size=16384)
    async def page(request):
        if not secrets.compare_digest(request.query.get('session',''),setup.secret):
            raise web.HTTPForbidden(text='Откройте полную ссылку подключения из чата.')
        return web.Response(text=setup.page(),content_type='text/html')
    async def submit(request):
        if request.headers.get('Origin') not in (None,'','null',setup.origin):
            raise web.HTTPForbidden()
        data=await request.post()
        if not secrets.compare_digest(str(data.get('session','')),setup.secret):
            raise web.HTTPForbidden()
        async with setup.lock:
            error=''
            if setup.stage!='connected':
                if setup.attempts>=12:
                    return web.Response(status=429,text='Слишком много попыток. Откройте новое подключение.')
                setup.attempts+=1
                try:
                    await setup.submit(data)
                except ValueError:
                    error='Проверьте введённые данные. Номер указывается с кодом страны.'
                except Exception as exc:
                    from telethon import errors
                    from telegram_account import TelegramFolderError
                    if isinstance(exc,errors.FloodWaitError):
                        setup.deadline=0
                        error='Telegram ограничил попытки входа. Подождите и откройте новое подключение позже.'
                    elif isinstance(exc,TelegramFolderError):
                        error=str(exc)
                    else:
                        error='Вход не завершён. Проверьте код, пароль и соединение. Если код истёк, откройте новое подключение.'
            setup.status()
            return web.Response(text=setup.page(error),content_type='text/html')
    app.router.add_get('/',page)
    async def qr_image(request):
        if not secrets.compare_digest(request.query.get('session',''),setup.secret):
            raise web.HTTPForbidden()
        if setup.stage!='qr' or setup.qr_svg is None:
            raise web.HTTPNotFound()
        return web.Response(body=setup.qr_svg,content_type='image/svg+xml')
    app.router.add_get('/qr.svg',qr_image)
    app.router.add_post('/connect',submit)
    return app


async def run(state_path):
    load_dotenv(ROOT/'.env')
    setup=TelegramSetup(state_path)
    # Выделяем свободный порт до публикации ссылки.
    import socket
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    setup.origin=f'http://127.0.0.1:{sock.getsockname()[1]}'
    setup.url=setup.origin+'/?session='+setup.secret
    runner=web.AppRunner(await create_app(setup),access_log=None)
    await runner.setup()
    await web.SockSite(runner,sock).start()
    setup.status()
    print('Откройте в браузере на этом компьютере (ссылка работает 30 минут):',flush=True)
    print(setup.url,flush=True)
    print('Не закрывайте это окно, пока страница не покажет «Telegram подключён».',flush=True)
    try:
        while time.time()<setup.deadline:
            await asyncio.sleep(1)
            if setup.stage=='connected':
                await asyncio.sleep(60)
                return
    finally:
        if setup.qr_task and not setup.qr_task.done():
            setup.qr_task.cancel()
            await asyncio.gather(setup.qr_task,return_exceptions=True)
        if setup.client:
            await setup.client.disconnect()
        await runner.cleanup()
        if setup.stage!='connected':
            setup.stage='expired'
            setup.status()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--state',type=Path,required=True)
    asyncio.run(run(parser.parse_args().state))
