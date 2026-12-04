"""Чтение состава папки личного Telegram. Сообщения не отправляет и не читает историю."""
from dataclasses import dataclass


class TelegramFolderError(RuntimeError):
    """Безопасное сообщение без ответа сервера, номера телефона и ключей."""


@dataclass(frozen=True)
class FolderGroup:
    id: int
    title: str


def folder_title(folder) -> str:
    title = getattr(folder, "title", "")
    return getattr(title, "text", title) if title else ""


def select_folder(filters, name: str):
    expected = " ".join(name.casefold().split())
    found = [item for item in filters if " ".join(folder_title(item).casefold().split()) == expected]
    if not expected or len(found) != 1:
        raise TelegramFolderError("Не найдена единственная папка «МЫ». Проверьте её название в подключённом аккаунте Telegram.")
    return found[0]


async def folder_groups(client, name: str = "МЫ", *, entity_cache=None, group_ids=None) -> tuple[int, list[FolderGroup]]:
    """Получить только группы явной папки, включая закреплённые и общие папки.

    Автоматические категории требуют отдельной проверки семантики Telegram:
    до её реализации не выдаём неполный или расширенный список.
    """
    from telethon import functions, types, utils

    result = await client(functions.messages.GetDialogFiltersRequest())
    folder = select_folder(getattr(result, "filters", result), name)
    if getattr(folder, "groups", False):
        raise TelegramFolderError("В папке включено автоматическое добавление всех групп. Чтение остановлено: сначала нужно проверить её состав, чтобы не захватить посторонние группы.")
    excluded = {utils.get_peer_id(peer) for peer in getattr(folder, "exclude_peers", [])}
    peers = {utils.get_peer_id(peer): peer for peer in [*getattr(folder, "pinned_peers", []), *getattr(folder, "include_peers", [])]}
    groups = []
    for key, peer in peers.items():
        if key in excluded or (group_ids is not None and key not in group_ids):
            continue
        import time
        cached=entity_cache.get(key) if entity_cache is not None else None
        if cached and cached[0]>time.monotonic():
            entity=cached[1]
        else:
            entity = await client.get_entity(peer)
            if entity_cache is not None:
                entity_cache[key]=(time.monotonic()+180,entity)
        is_group = isinstance(entity, types.Chat) or (isinstance(entity, types.Channel) and entity.megagroup)
        if not is_group or getattr(entity, "deactivated", False) or getattr(entity, "left", False):
            continue
        groups.append(FolderGroup(utils.get_peer_id(entity), entity.title))
    if not groups:
        raise TelegramFolderError("В папке не найдены доступные группы. Наблюдение не запущено.")
    return folder.id, sorted(groups, key=lambda group: (group.title.casefold(), group.id))
