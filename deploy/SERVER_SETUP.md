# Перенос бота на бесплатный сервер Oracle Cloud

После переноса бот работает круглосуточно без ноутбука: читает отчёты в группах, закрывает визиты
и пишет вам в Telegram, как сейчас.

Главное правило: **бот должен работать только в одном месте.** Пока он работает на сервере,
не запускайте его на ноутбуке, иначе визиты будут обрабатываться дважды.

---

## Шаг 1. Регистрация в Oracle Cloud (делаете вы)

1. Откройте https://www.oracle.com/cloud/free/ и нажмите **Start for free**.
2. Заполните данные. **Home Region** выберите один раз и навсегда, позже его не поменять.
   Ближе всего к Узбекистану: **Germany Central (Frankfurt)** или **UAE East (Dubai)**.
3. Введите банковскую карту. Oracle проверит её небольшой временной суммой и вернёт её.
   За бесплатные ресурсы деньги не списываются. Карту вводите только вы.
4. Дождитесь письма об активации аккаунта (обычно от нескольких минут до часа).

## Шаг 2. Создание сервера (делаете вы)

1. В консоли Oracle: меню ☰ → **Compute** → **Instances** → **Create instance**.
2. **Name**: `altegio-bot`.
3. **Image and shape** → **Edit**:
   - Image: **Ubuntu 24.04** (Change image → Ubuntu).
   - Shape: **Ampere** → **VM.Standard.A1.Flex**, 1 OCPU и 6 GB памяти. Это входит в бесплатный лимит.
   - Если пишет **Out of capacity**, выберите другой Availability Domain или попробуйте позже.
     Запасной вариант: **VM.Standard.E2.1.Micro** (AMD, 1 GB). Боту хватит и его.
4. **Add SSH keys** → **Generate a key pair for me** → нажмите **Save private key**.
   Файл (например `ssh-key-2026-12-10.key`) положите в папку `C:\Users\balnu\.ssh\`.
   Это ключ от сервера, никому его не пересылайте.
5. Нажмите **Create**. Через 1–2 минуты статус станет **Running**.
   Запишите **Public IP address** со страницы сервера.

## Шаг 3. Архив бота на ноутбуке

В PowerShell на ноутбуке:

```powershell
cd C:\Users\balnu\Documents\altegio-bot\repo
powershell -ExecutionPolicy Bypass -File deploy\pack_for_server.ps1
```

Скрипт **остановит бота на ноутбуке** и создаст архив `C:\Users\balnu\Documents\altegio-bot\altegio-bot.tar.gz`
(код, `.env` с ключами, база и вход в Telegram). Архив никому не пересылайте.

## Шаг 4. Копирование на сервер

В PowerShell (вместо `IP` подставьте адрес сервера, вместо имени ключа — свой файл):

```powershell
icacls "$HOME\.ssh\ssh-key-2026-12-10.key" /inheritance:r /grant:r "$($env:USERNAME):R"
```

```powershell
scp -i "$HOME\.ssh\ssh-key-2026-12-10.key" C:\Users\balnu\Documents\altegio-bot\altegio-bot.tar.gz C:\Users\balnu\Documents\altegio-bot\repo\deploy\install.sh ubuntu@IP:~
```

Первая команда нужна один раз: без неё ssh откажется использовать ключ.
При первом подключении спросит `Are you sure you want to continue connecting` — ответьте `yes`.

## Шаг 5. Установка

```powershell
ssh -i "$HOME\.ssh\ssh-key-2026-12-10.key" ubuntu@IP
```

На сервере:

```bash
sudo bash install.sh altegio-bot.tar.gz
```

Установка занимает 3–5 минут. В конце должно быть **ГОТОВО: бот работает**.
Проверьте в Telegram, что бот отвечает. После этого удалите архив на ноутбуке
и с сервера (`rm ~/altegio-bot.tar.gz`).

---

## Управление ботом на сервере

Подключиться: `ssh -i "$HOME\.ssh\ssh-key-2026-12-10.key" ubuntu@IP`, затем:

| Что | Команда |
|---|---|
| Работает ли | `sudo systemctl status altegio-bot` |
| Журнал в реальном времени (выход Ctrl+C) | `sudo journalctl -u altegio-bot -f` |
| Перезапустить | `sudo systemctl restart altegio-bot` |
| Остановить | `sudo systemctl stop altegio-bot` |
| Изменить ключи | `sudo nano /opt/altegio-bot/.env`, затем перезапустить |

Бот сам запускается после перезагрузки сервера и перезапускается через 10 секунд после сбоя.

## Обновление кода

На ноутбуке собрать архив только с кодом (бот на ноутбуке не трогается, база на сервере сохраняется):

```powershell
powershell -ExecutionPolicy Bypass -File deploy\pack_for_server.ps1 -CodeOnly
```

Скопировать его как в шаге 4 и на сервере выполнить `sudo bash install.sh altegio-bot.tar.gz`.

## Вернуть бота на ноутбук

1. На сервере: `sudo systemctl stop altegio-bot` и `sudo systemctl disable altegio-bot`.
2. Забрать свежую базу:
   `scp -r -i "$HOME\.ssh\ssh-key-2026-12-10.key" ubuntu@IP:/opt/altegio-bot/data C:\Users\balnu\Documents\altegio-bot\repo\`
   (если ssh откажет в доступе к папке, сначала на сервере: `sudo cp -r /opt/altegio-bot/data ~ && sudo chown -R ubuntu ~/data`, и копируйте `ubuntu@IP:~/data`).
3. Запустить бота на ноутбуке как раньше.

## Важно про бесплатный Oracle

- Oracle может остановить бесплатный сервер, если он долго почти не нагружен. Бот нагружает его
  мало. Чтобы этого избежать, в консоли можно перевести аккаунт на **Pay As You Go**
  (Billing → Upgrade). Бесплатные ресурсы при этом остаются бесплатными, оплата идёт только за то,
  что сверх лимита. Перед переводом проверьте текущие условия на сайте Oracle.
- Время от времени забирайте копию базы (команда из пункта «Вернуть бота на ноутбук», шаг 2),
  чтобы не потерять историю, если с сервером что-то случится.
