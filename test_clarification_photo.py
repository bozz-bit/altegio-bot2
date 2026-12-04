import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from clarification_photo import ClarificationPhotos, payment_question
from test_clarification_inbox import ClarificationInboxTests
from test_locations import OWNER


class NearbyPhotoTests(unittest.IsolatedAsyncioTestCase):
    async def test_attached_album_wins_over_closer_unrelated_photo(self):
        stamp=datetime(2026,12,4,12,tzinfo=timezone.utc)
        source=NS(id=100,date=stamp,photo=False,grouped_id=500)
        def photo(key, album):
            return NS(id=key,date=stamp,photo=True,grouped_id=album,file=NS(size=100))
        async def messages(group, **kw):
            if kw['reverse']:
                yield photo(101,600)
                yield photo(102,500)
                yield photo(103,500)
        client=NS(get_messages=AsyncMock(return_value=source),iter_messages=messages,
                  download_media=AsyncMock(return_value=b'image'))
        provider=ClarificationPhotos(None,timezone.utc);provider.client=client
        result=await provider._nearest(-10,100)
        self.assertEqual(len(result),2)
        self.assertEqual([c.args[0].id for c in client.download_media.await_args_list],[102,103])

    async def test_nearest_time_and_same_day_only(self):
        stamp=datetime(2026,12,4,12,tzinfo=timezone.utc)
        def photo(key, minutes):
            return NS(id=key,date=stamp+timedelta(minutes=minutes),photo=True,file=NS(size=100))
        source=NS(id=100,date=stamp,photo=False)
        async def messages(group, **kw):
            yield photo(101, 2) if kw['reverse'] else photo(99, -5)
        client=NS(get_messages=AsyncMock(return_value=source),iter_messages=messages,
                  download_media=AsyncMock(return_value=b'image'))
        provider=ClarificationPhotos(None,timezone.utc);provider.client=client
        self.assertEqual(await provider._nearest(-10,100),[(b'image','04.12.2026 12:02')])
        self.assertEqual(client.download_media.await_args.args[0].id,101)
        async def other_day(*a, **kw):
            yield photo(99, -1440)
        client.iter_messages=other_day
        client.download_media.reset_mock()
        self.assertIsNone(await provider._nearest(-10,100))
        client.download_media.assert_not_awaited()

    def test_only_payment_method_questions(self):
        for text in ['Какой способ оплаты?', '600 000 оплачены наличными или переводом?', 'Наличные или перевод?']:
            self.assertTrue(payment_question(text))
        for text in ['Уточните дату визита.', 'Укажите сумму оплаты.', 'Долг не совпадает.']:
            self.assertFalse(payment_question(text))


class PhotoQuestionTests(ClarificationInboxTests):
    async def test_photo_before_prompt_and_reply_binding_survives_failure(self):
        self.engine.photos=NS(nearest=AsyncMock(return_value=[(b'photo','04.12.2026 12:00')]))
        self.f.bot.send_photo=AsyncMock()
        key=self.add()
        await self.engine.show_question(OWNER,OWNER,key)
        self.f.bot.send_photo.assert_awaited_once()
        self.assertTrue(await self.reply('Наличными', self.engine.queue.case(key)['question_message']))
        other=self.add(question='Когда следующий визит?')
        self.engine.photos.nearest.reset_mock()
        await self.engine.show_question(OWNER,OWNER,other)
        self.engine.photos.nearest.assert_not_awaited()
        third=self.add()
        self.engine.photos.nearest.side_effect=TimeoutError()
        await self.engine.show_question(OWNER,OWNER,third)
        self.assertEqual(self.engine.queue.case(third)['state'],'waiting')

    async def test_ignored_branch_does_not_fetch_photos(self):
        key=self.add()
        case=self.engine.queue.case(key)
        self.engine.queue.inbox.ignore_locations(OWNER,{case['location']})
        self.engine.photos=NS(nearest=AsyncMock())
        await self.engine.show_question(OWNER,OWNER,key)
        self.engine.photos.nearest.assert_not_awaited()
