import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from zoneinfo import ZoneInfo

from aiogram import Dispatcher
from aiogram.types import Message
from locations import LOCATIONS,short_title
from report_watch import ReportInbox
from storage import Store
from test_locations import OWNER,CHAT,FIRST,message,callback
from watch_menu import register_watch


class WatchMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(str(Path(self.tmp.name)/'db.sqlite3'))
        self.store.set_location(OWNER,CHAT,FIRST)
        self.inbox=ReportInbox(self.store.db)
        self.inbox.bind(OWNER,-10,'Группа',FIRST)
        self.inbox.enable(OWNER,True)
        self.inbox.cursor(-10,1,OWNER,FIRST)
        self.inbox.accept(self.inbox.groups()[0],SimpleNamespace(id=2,raw_text='Клиентка\nПо аб 1/5\nСлед визит 12.12',date=datetime(2026,11,29,21,tzinfo=timezone.utc)))
        self.key=self.inbox.queued(OWNER)[0][0]
        self.parse=AsyncMock()
        self.handlers=register_watch(Dispatcher(),lambda:self.store,lambda user:user.id==OWNER,
            LOCATIONS,short_title,{},lambda:datetime(2026,11,30).date(),ZoneInfo('Asia/Qyzylorda'),self.parse)
        self.patches=[patch.object(Message,'answer',new=AsyncMock()),patch.object(Message,'edit_reply_markup',new=AsyncMock())]
        for p in self.patches:p.start()

    async def asyncTearDown(self):
        for p in reversed(self.patches):p.stop()
        self.store.close()
        self.tmp.cleanup()

    async def test_open_is_once_and_passes_source_date_to_existing_confirmation_flow(self):
        c=callback(f'watch:open:{self.key}')
        await self.handlers['callback'](c)
        self.parse.assert_awaited_once()
        m=self.parse.await_args.args[0]
        self.assertEqual(m.from_user.id,OWNER)
        self.assertIn('Дата визита: 30.11.2026',m.text)
        await self.handlers['callback'](c)
        self.parse.assert_awaited_once()

    async def test_existing_draft_is_not_overwritten_and_report_stays_queued(self):
        day=datetime(2026,11,30).date()
        self.store.save_draft(OWNER,CHAT,FIRST,[{'role':'user','content':'Старый отчёт'},{'role':'assistant','content':'Уточните'}],day)
        await self.handlers['callback'](callback(f'watch:open:{self.key}'))
        self.parse.assert_not_awaited()
        self.assertEqual(len(self.inbox.queued(OWNER)),1)

    async def test_other_admin_cannot_open_owners_report(self):
        c=callback(f'watch:open:{self.key}')
        c.from_user=c.from_user.model_copy(update={'id':OWNER+1})
        await self.handlers['callback'](c)
        self.parse.assert_not_awaited()
        self.assertEqual(len(self.inbox.queued(OWNER)),1)
