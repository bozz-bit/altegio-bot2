import unittest
from unittest.mock import AsyncMock,MagicMock,patch
from aiogram.types import Message,User
import bot
from test_locations import OWNER,message,callback


class BotMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_opening_menu_does_not_parse_or_reset_current_report(self):
        store=MagicMock();parser=AsyncMock()
        with patch.object(bot,'ALLOWED',{OWNER}),patch.object(bot,'store',store),patch.object(bot,'parse_report',parser),patch.object(Message,'answer',new_callable=AsyncMock) as answer:
            await bot.menu(message().model_copy(update={'text':'/menu'}))
            await bot.menu_callback(callback('nav:menu'))
            self.assertEqual(answer.await_count,2)
            self.assertTrue(answer.call_args.kwargs['reply_markup'].is_persistent)
            self.assertFalse(answer.call_args.kwargs['reply_markup'].one_time_keyboard)
        self.assertFalse(store.method_calls)
        parser.assert_not_awaited()

    async def test_unknown_user_cannot_open_private_bot_menu(self):
        m=message().model_copy(update={'from_user':User(id=OWNER+1,is_bot=False,first_name='Другой')})
        with patch.object(bot,'ALLOWED',{OWNER}),patch.object(Message,'answer',new_callable=AsyncMock) as answer:
            await bot.menu(m)
            answer.assert_not_awaited()

    async def test_native_command_menu_contains_a_main_menu_entry(self):
        api=AsyncMock()
        await bot.configure_menu(api)
        commands=api.set_my_commands.call_args.args[0]
        self.assertEqual(commands[0].command,'menu')
        self.assertEqual(api.set_chat_menu_button.call_args.kwargs['menu_button'].type,'commands')
