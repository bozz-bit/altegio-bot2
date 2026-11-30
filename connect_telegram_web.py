"""Локальный вход Telegram: секреты вводятся пользователем только в форму localhost."""
import argparse
import asyncio
import html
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

    def status(self):
        self.state_path.parent.mkdir(parents=True,exist_ok=True)
        self.state_path.write_text(json.dumps({'status':self.stage,'url':self.url}),encoding='utf-8')

    def page(self,error=''):
        secret=html.escape(self.secret,quote=True)
        if self.stage=='connected':
            content='<h1>Telegram подключён</h1><p>Сеанс сохранён на этом компьютере. Вернитесь в чат и напишите «готово».</p><p>Чтение групп включается отдельно в боте.</p>'
        else:
            fields={
              'credentials':'<label>api_id<input name="api_id" inputmode="numeric" required></label><label>api_hash<input name="api_hash" type="password" required></label><label>Номер Telegram с кодом страны<input name="phone" type="tel" placeholder="+998…" required></label>',
              'code':'<label>Код входа из Telegram<input name="login_code" type="password" autocomplete="one-time-code" required></label>',
              'password':'<label>Пароль двухэтапной проверки Telegram<input name="password" type="password" required></label>',
              'folder':'<p>Вход выполнен. Проверьте, что в Telegram есть папка «МЫ» с явно добавленными группами.</p>'}[self.stage]
            content=f'<h1>Подключение Telegram</h1><p>Локальная форма для аккаунта, из которого будут читаться группы папки «МЫ».</p><p>Код входа и пароль не сохраняются. Telegram покажет новый сеанс в «Устройствах».</p><p class="error">{html.escape(error)}</p><form method="post" action="/connect" autocomplete="off"><input type="hidden" name="session" value="{secret}">{fields}<button>Продолжить</button></form>'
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

    async def submit(self,data):
        from telethon import TelegramClient,errors
        if self.stage=='credentials':
            api_id=data.get('api_id','').strip()
            api_hash=data.get('api_hash','').strip()
            phone=data.get('phone','').strip()
            if not api_id.isascii() or not api_id.isdigit() or int(api_id)<=0 or not re.fullmatch('[a-fA-F0-9]{32}',api_hash) or not re.fullmatch(r'\+\d{8,15}',phone):
                raise ValueError('Проверьте api_id, api_hash и номер с кодом страны.')
            self.api_id,self.api_hash,self.phone=int(api_id),api_hash,phone
            (ROOT/'data').mkdir(exist_ok=True)
            if self.client:
                await self.client.disconnect()
            self.client=TelegramClient(str(ROOT/'data/telegram-user'),self.api_id,self.api_hash,
                receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,
                device_model='Lalaser report reader',app_version='1.0')
            await self.client.connect()
            if await self.client.is_user_authorized():
                self.stage='folder'
                await self.finish()
                return
            sent=await self.client.send_code_request(phone)
            self.phone_code_hash=sent.phone_code_hash
            self.stage='code'
        elif self.stage=='code':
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


async def create_app(setup):
    @web.middleware
    async def protect(request,handler):
        if request.host != setup.origin.removeprefix('http://') or time.time()>setup.deadline:
            raise web.HTTPForbidden(text='Откройте действующую ссылку из чата.')
        response=await handler(request)
        response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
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
    try:
        while time.time()<setup.deadline:
            await asyncio.sleep(1)
            if setup.stage=='connected':
                await asyncio.sleep(60)
                return
    finally:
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
