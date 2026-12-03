import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch

from aiohttp.test_utils import TestClient,TestServer
from connect_telegram_web import TelegramSetup,create_app


class SetupWebTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.setup=TelegramSetup(Path(self.tmp.name)/'state.json')
        self.setup.submit=AsyncMock()
        self.client=TestClient(TestServer(await create_app(self.setup)))
        await self.client.start_server()
        self.setup.origin=str(self.client.make_url('/')).rstrip('/')

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def test_link_requires_full_secret_and_has_no_store_headers(self):
        self.assertEqual((await self.client.get('/')).status,403)
        response=await self.client.get('/?session='+self.setup.secret)
        self.assertEqual(response.status,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertIn('api_hash',await response.text())

    async def test_bad_origin_or_csrf_never_attempts_telegram_login(self):
        response=await self.client.post('/connect',data={'session':self.setup.secret},headers={'Origin':'https://example.invalid'})
        self.assertEqual(response.status,403)
        response=await self.client.post('/connect',data={'session':'wrong'})
        self.assertEqual(response.status,403)
        self.setup.submit.assert_not_awaited()

    async def test_secret_submission_does_not_echo_values(self):
        response=await self.client.post('/connect',data={'session':self.setup.secret,'api_hash':'do-not-echo','phone':'+10000000000'})
        body=await response.text()
        self.assertEqual(response.status,200)
        self.assertNotIn('do-not-echo',body)
        self.assertNotIn('+10000000000',body)
        self.setup.submit.assert_awaited_once()

    async def test_server_exception_does_not_leak_phone_or_code(self):
        self.setup.submit.side_effect=RuntimeError('private-phone-code')
        response=await self.client.post('/connect',data={'session':self.setup.secret,'login_code':'do-not-echo'})
        body=await response.text()
        self.assertNotIn('private-phone-code',body)
        self.assertNotIn('do-not-echo',body)

    async def test_qr_image_requires_session_and_is_not_cached(self):
        self.setup.stage='qr'
        self.setup.qr_svg=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
        self.assertEqual((await self.client.get('/qr.svg')).status,403)
        response=await self.client.get('/qr.svg?session='+self.setup.secret)
        self.assertEqual(response.status,200)
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertIn("img-src 'self'",response.headers['Content-Security-Policy'])
        page=await self.client.get('/?session='+self.setup.secret)
        body=await page.text()
        self.assertIn('http-equiv="refresh"',body)
        self.assertIn('Настройки → Устройства',body)


class QRFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.setup=TelegramSetup(Path(self.tmp.name)/'state.json')
        self.setup.stage='qr'
        self.setup.client=AsyncMock()
        self.task=None

    async def asyncTearDown(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
        self.tmp.cleanup()

    async def until(self,predicate):
        for _ in range(50):
            if predicate():return
            await asyncio.sleep(0)
        self.fail('QR task did not reach expected state')

    async def test_qr_method_accepts_keys_without_phone_or_sms(self):
        self.setup.stage='credentials'
        with patch.object(self.setup,'begin_qr',new=AsyncMock()) as begin,patch('connect_telegram_web.ROOT',Path(self.tmp.name)):
            await self.setup.submit({'api_id':'123','api_hash':'a'*32,'method':'qr'})
        begin.assert_awaited_once()
        self.setup.client.send_code_request.assert_not_awaited()

    async def test_waiter_starts_before_qr_is_published_and_secret_is_not_written(self):
        event=asyncio.Event()
        started=asyncio.Event()
        async def wait():
            self.assertIsNone(self.setup.qr_svg)
            started.set()
            await event.wait()
        self.setup.client.qr_login.return_value=SimpleNamespace(url='tg://login?token=private-test-token',wait=wait)
        self.task=asyncio.create_task(self.setup.wait_for_qr())
        await self.until(lambda:self.setup.qr_svg is not None)
        self.assertTrue(started.is_set())
        self.assertIn(b'<svg',self.setup.qr_svg)
        state=self.setup.state_path.read_text()
        self.assertNotIn('private-test-token',state)
        self.assertNotIn('private-test-token',self.setup.page())
        self.setup.client.send_code_request.assert_not_awaited()

    async def test_expired_qr_is_reissued_without_sms(self):
        event=asyncio.Event()
        first=SimpleNamespace(url='tg://login?token=old-test',wait=AsyncMock(side_effect=asyncio.TimeoutError))
        second=SimpleNamespace(url='tg://login?token=new-test',wait=event.wait)
        self.setup.client.qr_login.side_effect=[first,second]
        self.task=asyncio.create_task(self.setup.wait_for_qr())
        await self.until(lambda:self.setup.qr_version==2)
        self.assertEqual(self.setup.stage,'qr')
        self.setup.client.send_code_request.assert_not_awaited()

    async def test_two_factor_password_is_requested_without_bypass(self):
        from telethon import errors
        self.setup.client.qr_login.return_value=SimpleNamespace(url='tg://login?token=test',wait=AsyncMock(side_effect=errors.SessionPasswordNeededError(None)))
        await self.setup.wait_for_qr()
        self.assertEqual(self.setup.stage,'password')
        self.assertIsNone(self.setup.qr_svg)
        self.setup.client.set_receive_updates.assert_awaited_with(False)
        self.assertIn('Пароль двухэтапной',self.setup.page())

    async def test_success_uses_normal_folder_and_key_saving_completion(self):
        self.setup.client.qr_login.return_value=SimpleNamespace(url='tg://login?token=test',wait=AsyncMock())
        async def finish():self.setup.stage='connected'
        with patch.object(self.setup,'finish',new=AsyncMock(side_effect=finish)) as complete:
            await self.setup.wait_for_qr()
        complete.assert_awaited_once()
        self.assertEqual(self.setup.stage,'connected')
        self.assertIsNone(self.setup.qr_svg)
