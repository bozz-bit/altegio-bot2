"""Однократный вход с локального терминала и проверка папки «МЫ».

    python connect_telegram.py

Код и пароль вводятся только на этом компьютере, без печати и сохранения.
Состав папки сохраняется локально для последующей привязки групп к филиалам.
Наблюдение и закрытие визитов этот скрипт не запускает.
"""
import asyncio
from dataclasses import asdict
from getpass import getpass
import json
import os
from pathlib import Path
import re
import sys

from dotenv import load_dotenv, set_key

from telegram_account import TelegramFolderError, folder_groups

ROOT = Path(__file__).resolve().parent


def credentials():
    api_id = os.getenv("TELEGRAM_API_ID", "").strip() or input("Telegram api_id (my.telegram.org): ").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip() or getpass("Telegram api_hash: ").strip()
    if not api_id.isascii() or not api_id.isdigit() or int(api_id) <= 0 or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
        raise TelegramFolderError("Некорректные api_id/api_hash. Они выдаются на my.telegram.org, это не токен бота.")
    return int(api_id), api_hash


async def connect(api_id, api_hash):
    from telethon import TelegramClient, errors

    directory = ROOT / "data"
    directory.mkdir(exist_ok=True)
    client = TelegramClient(str(directory / "telegram-user"), api_id, api_hash,
                            device_model="Lalaser report reader", app_version="1.0",
                            request_retries=0, connection_retries=1,
                            flood_sleep_threshold=0, receive_updates=False)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            phone = input("Номер Telegram с кодом страны: ").strip()
            code_request = await client.send_code_request(phone)
            code = getpass("Код входа из Telegram: ").strip()
            try:
                await client.sign_in(phone, code, phone_code_hash=code_request.phone_code_hash)
            except errors.SessionPasswordNeededError:
                await client.sign_in(password=getpass("Пароль двухэтапной проверки Telegram: "))
        if getattr(await client.get_me(), "bot", True):
            raise TelegramFolderError("Нужен личный аккаунт Telegram, не бот.")
        for key, value in (("TELEGRAM_API_ID", str(api_id)), ("TELEGRAM_API_HASH", api_hash)):
            set_key(str(ROOT / ".env"), key, value)
        name = os.getenv("TELEGRAM_REPORT_FOLDER", "МЫ")
        folder_id, groups = await folder_groups(client, name)
        output = {"folder_id": folder_id, "folder_name": name, "groups": [asdict(group) for group in groups]}
        # Запись только после полной успешной загрузки папки; старую конфигурацию не затираем при ошибке.
        target = directory / "telegram_folder.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
        print(f"Аккаунт подключён. В папке «{name}» найдено групп: {len(groups)}.")
        print("Список сохранён локально. Чтение отчётов и изменения Altegio пока не запущены.")
    finally:
        await client.disconnect()


def main():
    if not sys.stdin.isatty():
        print("Откройте локальный терминал и выполните python connect_telegram.py. Коды входа не вводятся в чат.")
        return 1
    load_dotenv(ROOT / ".env")
    try:
        api_id, api_hash = credentials()
        asyncio.run(connect(api_id, api_hash))
    except TelegramFolderError as exc:
        print(str(exc))
        return 1
    except (KeyboardInterrupt, EOFError):
        print("Подключение отменено.")
        return 1
    except Exception as exc:
        # Исключения Telegram могут содержать номер/параметры запроса. Не печатаем их.
        print(f"Не удалось завершить подключение ({type(exc).__name__}). Проверьте сеть, код и настройки Telegram.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
