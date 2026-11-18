"""Локальное окно получения User Token. Логин/пароль не сохраняются и не логируются."""
import json
import html
import secrets
import time
import threading
import os
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

import httpx
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
AUTH_URL = "https://api.alteg.io/api/v1/auth"


class ConnectionError(RuntimeError):
    """Только безопасные для показа сообщения; без ответов API и секретов."""


def authorize(partner: str, login: str, password: str) -> str:
    if not partner.strip():
        raise ConnectionError("Сначала сохраните ключ доступа в ALTEGIO_PARTNER_TOKEN файла .env.")
    if not login.strip() or not password:
        raise ConnectionError("Введите логин и пароль Altegio.")
    try:
        response = httpx.post(AUTH_URL, headers={
            "Authorization": "Bearer " + partner.strip(),
            "Accept": "application/vnd.api.v2+json",
            "Content-Type": "application/json",
        }, json={"login": login.strip(), "password": password}, timeout=25.0, follow_redirects=False)
    except httpx.HTTPError:
        raise ConnectionError("Нет подтверждённого ответа Altegio. Проверьте интернет и попробуйте ещё раз.") from None
    if response.status_code in (401, 403):
        raise ConnectionError("Altegio отклонил вход. Проверьте логин, пароль и ключ доступа Developer Hub.")
    if response.status_code == 429:
        raise ConnectionError("Altegio просит подождать перед следующей попыткой входа.")
    if response.status_code not in (200, 201):
        raise ConnectionError("Altegio не подтвердил вход. Попробуйте позже или проверьте доступ к API.")
    try:
        data = response.json()
        token = data["data"]["user_token"]
        if data.get("success") is not True or not isinstance(token, str) or not token or any(c.isspace() or ord(c) < 32 for c in token):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ConnectionError("Altegio не вернул пользовательский ключ. Настройки не изменены.") from None
    return token


def save_user_token(path: Path, token: str):
    if not path.is_file() or not token or any(c.isspace() or ord(c) < 32 for c in token):
        raise ConnectionError("Не удалось безопасно сохранить ключ в файл настроек.")
    try:
        set_key(str(path), "ALTEGIO_USER_TOKEN", token, quote_mode="always")
    except OSError:
        raise ConnectionError("Не удалось записать .env. Проверьте доступ к папке проекта.") from None


class SetupServer(ThreadingHTTPServer):
    def __init__(self, env_path: Path, state_path: Path | None = None):
        self.env_path, self.state_path = env_path, state_path
        self.code = secrets.token_urlsafe(32)
        self.completed = False
        self.connected_at = None
        self.attempts = 0
        self.auth_lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), SetupHandler)
        self.timeout = 1
        self.origin = f"http://127.0.0.1:{self.server_address[1]}"
        self.url = self.origin + "/?session=" + self.code
        self.write_state("waiting")

    def write_state(self, status):
        if self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.state_path.parent, delete=False) as target:
                json.dump({"status": status, "url": self.url}, target)
                temporary = target.name
            os.replace(temporary, self.state_path)

    def get_request(self):
        connection, address = super().get_request()
        # Браузер может заранее открыть пустое TCP-соединение. Оно не должно
        # блокировать остальные запросы или оставаться открытым бесконечно.
        connection.settimeout(15)
        return connection, address


class SetupHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Никогда не записываем данные входа или запросы в журнал.

    def reply(self, status, body="", *, redirect=False):
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        if redirect:
            self.send_header("Location", "/done?session=" + self.server.code)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def valid_host(self):
        return self.headers.get("Host") == self.server.origin.removeprefix("http://")

    def page(self, error=""):
        if self.server.completed:
            content = "<h1>Altegio подключён</h1><p>Пользовательский ключ сохранён в .env.</p><p>Вернитесь в чат и напишите <b>готово</b>. Затем проверим доступ к филиалам и перезапустим бота.</p>"
        else:
            content = f'''<h1>Подключение Altegio</h1>
<p>Введите логин и пароль вашего аккаунта <b>Altegio</b>, у которого есть доступ к клиникам.</p>
<p>Это локальная страница настройки Telegram-бота. Данные отправятся только в API Altegio. Программа не сохраняет пароль.</p>
<p class="error">{html.escape(error)}</p>
<form method="post" action="/connect" autocomplete="off">
<input type="hidden" name="code" value="{self.server.code}">
<label>Телефон или электронная почта Altegio<input name="login" required maxlength="254" autocomplete="off" autofocus></label>
<label>Пароль Altegio<input name="password" type="password" required maxlength="4096" autocomplete="off"></label>
<button type="submit">Подключить Altegio</button></form>
<p class="note">Пользовательский ключ сохранится автоматически. Вставлять его в чат не нужно.</p>'''
        return '''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Подключение Altegio</title>
<style>body{font:17px system-ui;background:#f4f5f8;color:#172033;margin:0;padding:32px}main{max-width:600px;margin:30px auto;background:white;padding:32px;border-radius:16px}h1{font-size:28px}p{line-height:1.5}label{display:block;margin:20px 0}input{display:block;box-sizing:border-box;width:100%;font:inherit;padding:12px;border:1px solid #aeb8c4;border-radius:8px;margin-top:6px}button{font:inherit;color:white;background:#3156d3;border:0;padding:13px 22px;border-radius:8px;cursor:pointer}.error{color:#ac2430}.note{font-size:14px;color:#526074}</style><main>''' + content + "</main></html>"

    def do_GET(self):
        parsed = urlsplit(self.path)
        values = parse_qs(parsed.query)
        provided = values.get("session", [""])[0]
        if not self.valid_host() or parsed.path not in ("/", "/done") or not secrets.compare_digest(provided, self.server.code):
            self.reply(403, "Откройте ссылку подключения из чата.")
            return
        self.reply(200, self.page())

    def do_POST(self):
        # Некоторые встроенные браузеры не передают Origin либо передают null.
        # Это допускается только вместе с секретным кодом формы, проверяемым ниже.
        origin = self.headers.get("Origin")
        if not self.valid_host() or origin not in (None, "", "null", self.server.origin) or self.path != "/connect":
            self.reply(403, "Запрос отклонён. Откройте страницу подключения из чата.")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384 or self.headers.get("Content-Type", "").split(";")[0] != "application/x-www-form-urlencoded":
                raise ValueError
            values = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True, max_num_fields=3)
            if set(values) != {"code", "login", "password"} or any(len(v) != 1 for v in values.values()):
                raise ValueError
            if not secrets.compare_digest(values["code"][0], self.server.code):
                raise ValueError
        except (ValueError, UnicodeError):
            self.reply(400, "Неверный запрос. Вернитесь на страницу подключения.")
            return
        with self.server.auth_lock:
            self.authorize_submission(values)

    def authorize_submission(self, values):
        if self.server.completed:
            self.reply(303, redirect=True)
            return
        if self.server.attempts >= 5:
            self.reply(429, self.page("Сделано пять попыток. Проверьте данные входа в Altegio и откройте новое окно подключения."))
            return
        self.server.attempts += 1
        self.server.write_state("connecting")
        try:
            partner = dotenv_values(self.server.env_path).get("ALTEGIO_PARTNER_TOKEN") or ""
            token = authorize(partner, values["login"][0], values["password"][0])
            save_user_token(self.server.env_path, token)
            self.server.completed = True
            self.server.connected_at = time.time()
            self.server.write_state("connected")
            self.reply(303, redirect=True)
        except ConnectionError as exc:
            self.server.write_state("error")
            self.reply(200, self.page(str(exc)))
        except Exception:
            self.server.write_state("error")
            self.reply(200, self.page("Не удалось завершить подключение. Данные входа не записывались на диск."))


def run_server(state_path=None):
    with SetupServer(ENV_PATH, state_path) as server:
        if state_path is None:
            print(server.url, flush=True)
        deadline = time.time() + 20 * 60
        while time.time() < deadline:
            server.handle_request()
            if server.connected_at and time.time() > server.connected_at + 60:
                return
        if not server.completed:
            server.write_state("expired")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    try:
        run_server(args.state)
    except Exception:
        if args.state:
            args.state.write_text(json.dumps({"status": "unavailable"}), encoding="utf-8")
