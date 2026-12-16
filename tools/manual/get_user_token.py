"""Получает новый ALTEGIO_USER_TOKEN по логину и паролю Altegio и записывает его в .env.
Логин и пароль вводятся только здесь, нигде не сохраняются и не выводятся."""
import getpass
import json
import re
import sys
import urllib.error
import urllib.request

from dotenv import dotenv_values

ENV = sys.argv[1] if len(sys.argv) > 1 else '.env'
partner = dotenv_values(ENV).get('ALTEGIO_PARTNER_TOKEN')
if not partner:
    sys.exit('В .env нет ALTEGIO_PARTNER_TOKEN.')
login = input('Логин Altegio (телефон или e-mail): ').strip()
password = getpass.getpass('Пароль (не отображается): ')
req = urllib.request.Request('https://api.alteg.io/api/v1/auth', method='POST',
                             data=json.dumps({'login': login, 'password': password}).encode(),
                             headers={'Authorization': f'Bearer {partner}', 'Accept': 'application/vnd.api.v2+json',
                                      'Content-Type': 'application/json'})
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        status, data = resp.status, json.load(resp)
except urllib.error.HTTPError as e:
    status = e.code
    try:
        data = json.load(e)
    except ValueError:
        data = {}
token = (data.get('data') or {}).get('user_token')
if status not in (200, 201) or not token:
    sys.exit(f'Altegio не выдал токен: {status} {(data.get("meta") or {}).get("message", "")}')
with open(ENV, encoding='utf-8') as f:
    text = f.read()
line = f'ALTEGIO_USER_TOKEN={token}'
if re.search(r'(?m)^ALTEGIO_USER_TOKEN=', text):
    text = re.sub(r'(?m)^ALTEGIO_USER_TOKEN=.*$', lambda _: line, text)
else:
    text = text.rstrip('\n') + '\n' + line + '\n'
with open(ENV, 'w', encoding='utf-8') as f:
    f.write(text)
print('Готово: новый токен записан в .env. Напишите Claude, что токен обновлён.')
