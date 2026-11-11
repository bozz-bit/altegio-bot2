"""Проверка бизнес-правил на реальных отчётах. Запуск: python test_rules.py"""
from datetime import date

from rules import build_plan

TODAY = date(2026, 11, 2)

DURDONA = {"client": "Дурдона", "time": "16:00", "report_date": None,
           "main_services": [{"name": "Отбеливание", "price": 686000}], "promo": False,
           "deposit_used": 300000, "payments": [{"method": "transfer", "amount": 386000}],
           "membership_visit": False, "pledge": 888000, "next_service": "ЛЭ Комплекс 1",
           "next_visit": {"day": 14, "month": 11, "time": "15:00"}, "total": 1274000, "questions": []}

OYGUL = {"client": "Ойгуль", "time": "12:00", "report_date": None,
         "main_services": [{"name": "Акция", "price": 550000}], "promo": True,
         "deposit_used": 0, "payments": [{"method": "cash", "amount": 550000}],
         "membership_visit": False, "pledge": 200000, "next_service": "ЛЭ Комплекс 1",
         "next_visit": {"day": 26, "month": 11, "time": "14:00"}, "total": 750000, "questions": []}

SYMBAT = {"client": "Сымбат", "time": "9:00", "report_date": None, "main_services": [],
          "promo": False, "deposit_used": 0, "payments": [], "membership_visit": True,
          "pledge": 0, "next_service": None,
          "next_visit": {"day": 31, "month": 1, "time": "09:00"}, "total": None, "questions": []}

for name, rep in [("Дурдона", DURDONA), ("Ойгуль", OYGUL), ("Сымбат", SYMBAT)]:
    plan = build_plan(rep, TODAY)
    assert not plan.questions, (name, plan.questions)
    print(name)
    for s in plan.steps:
        print("  -", s.text)

# акция с маленьким залогом должна вернуть вопрос
bad = dict(OYGUL, pledge=100000, total=650000)
assert build_plan(bad, TODAY).questions
print("OK")
