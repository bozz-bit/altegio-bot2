import http.client
import json
import tempfile
import threading
import socket
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import httpx
from dotenv import dotenv_values

from connect_altegio import AUTH_URL, ConnectionError, SetupServer, authorize, save_user_token


class AuthorizationTests(unittest.TestCase):
    def test_authorization_uses_partner_only_and_never_returns_password(self):
        response = httpx.Response(201, json={"success": True, "data": {"user_token": "user-test-token"}})
        with patch("connect_altegio.httpx.post", return_value=response) as post:
            self.assertEqual(authorize("partner-test", "owner@example.test", "test-password"), "user-test-token")
        self.assertEqual(post.call_args.args, (AUTH_URL,))
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer partner-test")
        self.assertEqual(post.call_args.kwargs["json"], {"login": "owner@example.test", "password": "test-password"})
        self.assertFalse(post.call_args.kwargs["follow_redirects"])

    def test_error_message_contains_no_raw_api_response_or_secret(self):
        with patch("connect_altegio.httpx.post", return_value=httpx.Response(401, text="secret-password token")):
            with self.assertRaises(ConnectionError) as caught:
                authorize("partner-test", "owner", "test-password")
        self.assertNotIn("test-password", str(caught.exception))
        self.assertNotIn("secret-password", str(caught.exception))

    def test_invalid_response_does_not_return_a_token(self):
        for data in ({"success": False, "data": {"user_token": "fake"}}, {"success": True, "data": {}},
                     {"success": True, "data": {"user_token": "bad\ntoken"}}):
            with patch("connect_altegio.httpx.post", return_value=httpx.Response(201, json=data)):
                with self.assertRaises(ConnectionError):
                    authorize("partner-test", "owner", "test-password")

    def test_missing_input_never_calls_api(self):
        with patch("connect_altegio.httpx.post") as post:
            for args in (("", "owner", "password"), ("partner", "", "password"), ("partner", "owner", "")):
                with self.assertRaises(ConnectionError):
                    authorize(*args)
            post.assert_not_called()

    def test_save_preserves_other_keys_and_stores_only_user_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("OPENAI_API_KEY=existing-openai-test\nALTEGIO_PARTNER_TOKEN=partner-test\nALTEGIO_USER_TOKEN=\n", encoding="utf-8")
            save_user_token(path, "user-test-token")
            values = dotenv_values(path)
            self.assertEqual(values["OPENAI_API_KEY"], "existing-openai-test")
            self.assertEqual(values["ALTEGIO_PARTNER_TOKEN"], "partner-test")
            self.assertEqual(values["ALTEGIO_USER_TOKEN"], "user-test-token")


class LocalSetupPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self.state = Path(self.tmp.name) / "state.json"
        self.env.write_text("ALTEGIO_PARTNER_TOKEN=partner-test\nALTEGIO_USER_TOKEN=\n", encoding="utf-8")
        self.server = SetupServer(self.env, self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def request(self, method, path, body=None, **headers):
        with closing(http.client.HTTPConnection(*self.server.server_address, timeout=5)) as connection:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode()

    def form(self, code=None):
        return urlencode({"code": self.server.code if code is None else code, "login": "owner@example.test", "password": "test-password"})

    def test_get_requires_secret_session_and_disables_caching(self):
        self.assertEqual(self.request("GET", "/")[0], 403)
        status, headers, body = self.request("GET", "/?session=" + self.server.code)
        self.assertEqual(status, 200)
        self.assertIn('type="password"', body)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_cross_origin_and_wrong_code_never_authorize(self):
        with patch("connect_altegio.authorize") as auth:
            result = self.request("POST", "/connect", self.form(), Origin="https://other.example", **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(result[0], 403)
            result = self.request("POST", "/connect", self.form("wrong"), Origin=self.server.origin, **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(result[0], 400)
            auth.assert_not_called()

    def test_success_saves_token_without_echoing_or_saving_login_password(self):
        with patch("connect_altegio.authorize", return_value="user-test-token") as auth:
            first = self.request("POST", "/connect", self.form(), Origin=self.server.origin, **{"Content-Type": "application/x-www-form-urlencoded"})
            second = self.request("POST", "/connect", self.form(), Origin=self.server.origin, **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual((first[0], second[0]), (303, 303))
            self.assertEqual(auth.call_count, 1)
        self.assertEqual(dotenv_values(self.env)["ALTEGIO_USER_TOKEN"], "user-test-token")
        self.assertEqual(json.loads(self.state.read_text())["status"], "connected")
        done = self.request("GET", "/done?session=" + self.server.code)[2]
        for secret in ("test-password", "owner@example.test", "user-test-token", "partner-test"):
            self.assertNotIn(secret, done)
            self.assertNotIn(secret, self.state.read_text())
        self.assertNotIn("test-password", self.env.read_text())
        self.assertNotIn("owner@example.test", self.env.read_text())

    def test_embedded_browser_without_origin_accepts_valid_secret_code(self):
        with patch("connect_altegio.authorize", return_value="user-test-token") as auth:
            result = self.request("POST", "/connect", self.form(), **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(result[0], 303)
            auth.assert_called_once()

    def test_null_origin_still_rejects_wrong_code(self):
        with patch("connect_altegio.authorize") as auth:
            result = self.request("POST", "/connect", self.form("wrong"), Origin="null", **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(result[0], 400)
            auth.assert_not_called()

    def test_null_origin_with_valid_code_connects(self):
        with patch("connect_altegio.authorize", return_value="user-test-token") as auth:
            result = self.request("POST", "/connect", self.form(), Origin="null", **{"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(result[0], 303)
            auth.assert_called_once()

    def test_browser_preconnected_idle_socket_does_not_block_form(self):
        with closing(socket.create_connection(self.server.server_address, timeout=2)):
            status, _, body = self.request("GET", "/?session=" + self.server.code)
        self.assertEqual(status, 200)
        self.assertIn("Подключение Altegio", body)

    def test_concurrent_submits_authorize_once_while_get_remains_responsive(self):
        entered, release = threading.Event(), threading.Event()
        results = []

        def slow_auth(*args):
            entered.set()
            release.wait(3)
            return "user-test-token"

        def submit():
            results.append(self.request("POST", "/connect", self.form(), Origin=self.server.origin,
                                        **{"Content-Type": "application/x-www-form-urlencoded"})[0])

        with patch("connect_altegio.authorize", side_effect=slow_auth) as auth:
            first = threading.Thread(target=submit)
            second = threading.Thread(target=submit)
            first.start()
            try:
                self.assertTrue(entered.wait(2))
                second.start()
                self.assertEqual(self.request("GET", "/?session=" + self.server.code)[0], 200)
            finally:
                release.set()
                first.join(timeout=4)
                if second.ident:
                    second.join(timeout=4)
            self.assertEqual(sorted(results), [303, 303])
            self.assertEqual(auth.call_count, 1)


if __name__ == "__main__":
    unittest.main()
