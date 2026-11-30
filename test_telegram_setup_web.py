import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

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
