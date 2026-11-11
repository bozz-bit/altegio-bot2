# Бот закрытия визитов Altegio

Поток: текст отчёта -> Claude (JSON) -> rules.py (проверки и правила) -> кнопка «Подтвердить» -> executor.py -> Altegio.

Запуск:
1. `pip install -r requirements.txt`
2. Скопировать `.env.example` в `.env` и заполнить.
3. Реализовать методы в `altegio.py` (сейчас заглушки).
4. `python test_rules.py` проверка правил, потом `python bot.py`.

Файлы: report_parser.py (промпт для Claude), rules.py (правила: предоплата, залог, акция),
altegio.py (API), executor.py (выполнение шагов), bot.py (Telegram).
