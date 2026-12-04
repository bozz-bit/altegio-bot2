"""Папки личного Telegram: без входа, сети, сообщений и изменения визитов."""
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import contextlib
import io

from telethon import types, utils

from telegram_account import TelegramFolderError, folder_groups, select_folder
import connect_telegram


def folder(**changes):
    values = dict(id=3, title=SimpleNamespace(text="МЫ"), pinned_peers=[], include_peers=[], exclude_peers=[], groups=False)
    return SimpleNamespace(**(values | changes))


def group(key=10):
    return types.Chat(id=key, title=f"Группа {key}", photo=types.ChatPhotoEmpty(), participants_count=2,
                      date=datetime(2026, 1, 1, tzinfo=timezone.utc), version=1)


class FolderTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_folder_supports_old_and_new_titles(self):
        for title in ("МЫ", SimpleNamespace(text="МЫ")):
            expected = folder(title=title)
            self.assertIs(select_folder([folder(title="ДРУГИЕ"), expected], " мы "), expected)
        for folders in ([], [folder(), folder()], [folder(title="МЫ все")]):
            with self.assertRaises(TelegramFolderError):
                select_folder(folders, "МЫ")

    async def test_only_explicit_folder_groups_dedup_pinned_and_exclusions(self):
        first, excluded = types.InputPeerChat(10), types.InputPeerChat(11)
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(include_peers=[first, excluded], pinned_peers=[first], exclude_peers=[excluded])]))
        client.get_entity.return_value = group()
        key, groups = await folder_groups(client)
        self.assertEqual(key, 3)
        self.assertEqual([item.id for item in groups], [utils.get_peer_id(group())])
        client.get_entity.assert_awaited_once_with(first)
        client.send_message.assert_not_awaited()
        client.get_messages.assert_not_awaited()
        client.get_dialogs.assert_not_awaited()

    async def test_missing_folder_never_reads_other_dialogs(self):
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(title="ДРУГИЕ")]))
        with self.assertRaises(TelegramFolderError):
            await folder_groups(client)
        client.get_entity.assert_not_awaited()

    async def test_selected_ids_do_not_even_resolve_other_folder_groups(self):
        first,other=types.InputPeerChat(10),types.InputPeerChat(11)
        client=AsyncMock(return_value=SimpleNamespace(filters=[folder(include_peers=[first,other])]))
        client.get_entity.return_value=group()
        _,groups=await folder_groups(client,group_ids={utils.get_peer_id(first)})
        self.assertEqual(len(groups),1)
        client.get_entity.assert_awaited_once_with(first)
        client.get_messages.assert_not_awaited()
        client.get_dialogs.assert_not_awaited()

    async def test_dynamic_groups_stop_before_broadening_scope(self):
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(groups=True)]))
        with self.assertRaises(TelegramFolderError):
            await folder_groups(client)
        client.get_entity.assert_not_awaited()
        client.get_dialogs.assert_not_awaited()

    async def test_private_chats_not_included_and_empty_folder_is_error(self):
        peer = types.InputPeerUser(12, 123)
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(include_peers=[peer])]))
        client.get_entity.return_value = types.User(id=12, first_name="Личный чат")
        with self.assertRaises(TelegramFolderError):
            await folder_groups(client)

    async def test_resolve_failure_does_not_return_partial_list(self):
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(include_peers=[types.InputPeerChat(10), types.InputPeerChat(11)])]))
        client.get_entity.side_effect = [group(), TimeoutError()]
        with self.assertRaises(TimeoutError):
            await folder_groups(client)

    async def test_supergroups_included_broadcast_channels_skipped(self):
        peers = [types.InputPeerChannel(10, 123), types.InputPeerChannel(11, 123)]
        client = AsyncMock(return_value=SimpleNamespace(filters=[folder(include_peers=peers)]))
        client.get_entity.side_effect = [
            types.Channel(id=10, title="Супергруппа", photo=types.ChatPhotoEmpty(), date=datetime.now(timezone.utc), megagroup=True),
            types.Channel(id=11, title="Канал", photo=types.ChatPhotoEmpty(), date=datetime.now(timezone.utc), broadcast=True)]
        _, groups = await folder_groups(client)
        self.assertEqual([item.id for item in groups], [-1000000000010])


class ConnectionEntryTests(unittest.TestCase):
    def test_noninteractive_run_never_prompts_or_connects(self):
        with patch.object(connect_telegram.sys.stdin, "isatty", return_value=False), patch.object(connect_telegram, "credentials") as credentials, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(connect_telegram.main(), 1)
        credentials.assert_not_called()

    def test_untrusted_exception_is_not_printed(self):
        output = io.StringIO()
        with patch.object(connect_telegram.sys.stdin, "isatty", return_value=True), patch.object(connect_telegram, "load_dotenv"), patch.object(connect_telegram, "credentials", side_effect=ValueError("secret-phone-and-code")), contextlib.redirect_stdout(output):
            self.assertEqual(connect_telegram.main(), 1)
        self.assertNotIn("secret-phone-and-code", output.getvalue())
