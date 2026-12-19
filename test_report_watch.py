import sqlite3
import unittest
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from zoneinfo import ZoneInfo

from report_watch import ReportInbox,report_candidate,scan_once
from telegram_account import FolderGroup, TelegramFolderError
from watch_menu import source_report

TEXT='Клиентка\nПо аб 1/5\nСлед сеанс: 25.12'


def message(key=11,text=TEXT):
    return SimpleNamespace(id=key,raw_text=text,date=datetime(2026,11,29,21,tzinfo=timezone.utc))


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.inbox=ReportInbox(self.db)
        self.inbox.bind(1,-10,'Группа',1357306)
        self.inbox.enable(1,True)
        self.inbox.cursor(-10,10,1,1357306)

    def tearDown(self):
        self.db.close()

    def test_candidate_avoids_chat_but_accepts_monetary_and_membership_reports(self):
        self.assertTrue(report_candidate(TEXT))
        self.assertTrue(report_candidate('Имя\nК оплате 650.000\nОплата перевод'))
        self.assertFalse(report_candidate('Доброе утро, кто сегодня работает?'))
        self.assertFalse(report_candidate('x'*12001))
        self.assertFalse(report_candidate('/main\nДата визита: 05.12.2026'))
        self.assertFalse(report_candidate('Сколько она в итоге оплатила?\n583 или 620?\nДата визита: 05.12.2026'))
        self.assertFalse(report_candidate('Сколько в итоге оплатила? Так и не получила ответа\nЗакрыли с оплатой 583 000\nДата визита: 05.12.2026'))
        self.assertTrue(report_candidate('3.12.26\nКлиентка\n14.30\n3с 1/5- 2.662.000\nСледующая процедура 12.01.27 10.00'))
        self.assertFalse(report_candidate('Добрый день, а где наличные 600 за вчера?'))
        self.assertFalse(report_candidate('Мастер\n#Отчёт 03.12\nНаличные 300000\nКоличество клиентов - 3\nРасходники'))
        self.assertFalse(report_candidate('Работаем с этим прайсом\nПродажа абонемента со скидкой 45%\nОплата полностью 300000'))
        self.assertFalse(report_candidate('ПЛАН ПРОДАЖ НА ДЕНЬ — 350,000\nПродажа полных абонементов\nПредоплаты'))
        self.assertFalse(report_candidate('Косметолог\nКол-во клиентов: 8\nОбщая оплата: 300000'))

    def test_payment_question_accepts_both_visit_time_formats(self):
        for time_line in ('14:30', '14.30', ' 14.30 '):
            for separator in ('\n', '\r\n'):
                with self.subTest(time_line=time_line, separator=repr(separator)):
                    report=separator.join(('Сколько в итоге оплатила?', 'Клиентка',
                                           time_line, 'Оплата перевод 650000'))
                    self.assertTrue(report_candidate(report))

    def test_payment_chatter_does_not_use_dotted_dates_or_amounts_as_times(self):
        for detail in ('05.12.2026', '14.300', 'Перевод 14.30', '24.30', '14.60'):
            with self.subTest(detail=detail):
                self.assertFalse(report_candidate(
                    f'Сколько в итоге оплатила?\n{detail}\nПеревели 650000'))

    def test_dotted_time_report_from_payment_question_enters_inbox(self):
        group=self.inbox.groups()[0]
        self.inbox.accept(group,message(11,'Сколько в итоге оплатила?\n14.300\nПеревели 650000'))
        report='Сколько в итоге оплатила?\nКлиентка\n14.30\nОплата перевод 650000'
        self.inbox.accept(group,message(12,report))
        entries=self.inbox.queued(1)
        self.assertEqual(len(entries),1)
        self.assertEqual(self.inbox.open(1,entries[0][0])[1],report)

    def test_dedup_and_owner_scoped_open_once(self):
        group=self.inbox.groups()[0]
        self.inbox.accept(group,message())
        self.inbox.accept(group,message())
        self.assertEqual(len(self.inbox.queued(1)),1)
        self.assertEqual(self.inbox.queued(2),[])
        key=self.inbox.queued(1)[0][0]
        self.assertIsNone(self.inbox.open(2,key))
        self.assertEqual(self.inbox.open(1,key)[1],TEXT)
        self.assertIsNone(self.inbox.open(1,key))

    def test_disable_or_rebind_during_network_read_cannot_queue_old_binding(self):
        group=self.inbox.groups()[0]
        self.inbox.enable(1,False)
        self.assertFalse(self.inbox.accept(group,message()))
        self.inbox.enable(1,True)
        self.inbox.bind(1,-10,'Группа',1309808)
        self.assertFalse(self.inbox.accept(group,message()))
        self.assertFalse(self.inbox.queued(1))

    def test_date_is_original_message_local_day_not_processing_day(self):
        result=source_report(TEXT,'2026-11-30T04:00:00+00:00',ZoneInfo('Asia/Qyzylorda'))
        self.assertIn('Дата визита: 30.11.2026',result)
        # 02:00 local: an evening report sent after midnight belongs to the previous working day.
        self.assertIn('Дата визита: 29.11.2026',source_report(TEXT,'2026-11-29T21:00:00+00:00',ZoneInfo('Asia/Qyzylorda')))
        explicit=TEXT+'\nДата 21.11'
        self.assertEqual(source_report(explicit,'2026-11-29T21:00:00+00:00',ZoneInfo('Asia/Qyzylorda')),explicit)

    def test_locked_scope_blocks_other_groups_rebinding_and_previously_queued_messages(self):
        self.inbox.bind(1,-20,'Другая',1309808)
        self.inbox.cursor(-20,10,1,1309808)
        other=next(g for g in self.inbox.groups() if g[0]==-20)
        self.assertTrue(self.inbox.accept(other,message()))
        key=self.inbox.queued(1)[0][0]
        self.inbox.lock_scope(1,{-10:1357306})
        self.assertEqual([g[0] for g in self.inbox.groups()],[-10])
        self.assertFalse(self.inbox.accept(other,message(12)))
        self.assertEqual(self.inbox.queued(1),[])
        self.assertIsNone(self.inbox.open(1,key))
        with self.assertRaises(ValueError):self.inbox.bind(1,-30,'Посторонняя',1309808)
        with self.assertRaises(ValueError):self.inbox.bind(1,-10,'Группа',1309808)
        self.inbox.bind(1,-10,'Новое название той же группы',1357306)


class ScanTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=sqlite3.connect(':memory:')
        self.inbox=ReportInbox(self.db)
        self.inbox.bind(1,-10,'Группа',1357306)
        self.inbox.enable(1,True)
        self.client=AsyncMock()
        self.patches=[patch('report_watch.folder_groups',new=AsyncMock(return_value=(3,[FolderGroup(-10,'Группа')]))),patch('report_watch.save_folder')]
        for p in self.patches:p.start()

    async def asyncTearDown(self):
        for p in reversed(self.patches):p.stop()
        self.db.close()

    async def test_first_pass_only_records_boundary_not_old_reports(self):
        self.client.get_messages.return_value=[message(100)]
        await scan_once(self.client,self.inbox)
        self.client.iter_messages.assert_not_called()
        self.assertEqual(self.inbox.groups()[0][-1],100)
        self.assertFalse(self.inbox.queued(1))

    async def test_followup_reads_only_mapped_group_and_persists_queue(self):
        from unittest.mock import MagicMock
        self.inbox.cursor(-10,10,1,1357306)
        async def stream(*args,**kwargs):
            yield message(11)
            yield message(12,'Служебное сообщение')
        self.client.iter_messages=MagicMock(side_effect=stream)
        await scan_once(self.client,self.inbox,allowed={1})
        self.client.iter_messages.assert_any_call(-10,min_id=10,reverse=True,limit=100)
        self.assertEqual(len(self.inbox.queued(1)),1)
        self.assertEqual(self.inbox.groups()[0][-1],12)
        self.client.send_message.assert_not_awaited()
        self.client.send_read_acknowledge.assert_not_awaited()

    async def test_removed_group_never_reads_messages_and_requires_rebind(self):
        with patch('report_watch.folder_groups',new=AsyncMock(return_value=(3,[FolderGroup(-11,'Другая')]))):
            await scan_once(self.client,self.inbox)
        self.client.get_messages.assert_not_awaited()
        self.client.iter_messages.assert_not_called()
        self.assertEqual(self.inbox.groups(),[])

    async def test_missing_folder_does_not_fall_back_to_dialogs(self):
        with patch('report_watch.folder_groups',new=AsyncMock(side_effect=ValueError('Нет папки'))):
            with self.assertRaises(ValueError):await scan_once(self.client,self.inbox)
        self.client.get_messages.assert_not_awaited()
        self.client.get_dialogs.assert_not_awaited()

    async def test_deleted_folder_disables_old_scope_until_explicit_rebind(self):
        with patch('report_watch.folder_groups',new=AsyncMock(side_effect=TelegramFolderError('Нет папки'))):
            with self.assertRaises(TelegramFolderError):await scan_once(self.client,self.inbox)
        self.assertEqual(self.inbox.groups(),[])
        self.client.get_messages.assert_not_awaited()


class EditedReportTests(unittest.TestCase):
    def test_edited_photo_caption_is_queued_owner_1912(self):
        import asyncio, sqlite3, time
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from report_watch import ReportInbox, recheck_edited
        db = sqlite3.connect(':memory:'); inbox = ReportInbox(db)
        inbox.in_scope = lambda *a: True
        now = datetime.now(timezone.utc)
        text = 'Визит по абонементу\nМина, 14:30\n965.000 - оплата наличными\nследующая запись: 21 января, 16:00'
        msgs = [SimpleNamespace(id=7, date=now, edit_date=now, raw_text=text),
                SimpleNamespace(id=6, date=now, edit_date=None, raw_text=text)]
        class Client:
            async def iter_messages(self, key, limit):
                for m in msgs: yield m
        client = Client(); client.iter_messages = Client.iter_messages.__get__(client)
        asyncio.run(recheck_edited(client, inbox, (-5, 1, 't', 9, 10), force=True))
        self.assertEqual(db.execute('SELECT message_id FROM watch_reports').fetchall(), [(7,)])


    def test_edit_window_until_nine_next_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from report_watch import edit_window_start
        tz = ZoneInfo('Asia/Tashkent')
        at = lambda *a: datetime(*a, tzinfo=tz).timestamp()
        self.assertEqual(edit_window_start(at(2026,12,20,8,59)), at(2026,12,19,0,0))
        self.assertEqual(edit_window_start(at(2026,12,20,9,0)), at(2026,12,20,0,0))
