"""Persistent, shared policy parameters; descriptions are never executable instructions."""
import json
from pathlib import Path


def load_rules(path=None):
    data=json.loads((Path(path) if path else Path(__file__).with_name('business_rules.json')).read_text(encoding='utf-8'))
    if data.get('version')!=1 or not isinstance(data.get('parameters'),dict):
        raise ValueError('Некорректный общий файл бизнес-правил.')
    p=data['parameters']
    numerator,denominator=p.get('opening_payment_numerator'),p.get('opening_payment_denominator')
    if type(numerator) is not int or type(denominator) is not int or not 0<numerator<=denominator:
        raise ValueError('Некорректная минимальная доля оплаты абонемента.')
    if type(p.get('minor_balance_threshold')) is not int or p['minor_balance_threshold']<0:
        raise ValueError('Некорректный порог мелких остатков.')
    if type(p.get('automatic_bonus_visits')) is not int or not 0<=p['automatic_bonus_visits']<=10:
        raise ValueError('Некорректное количество автоматически учитываемых бонусных сеансов.')
    if type(p.get('price_rounding')) is not int or not 0<=p["price_rounding"]<=50000:
        raise ValueError('Некорректный допуск округления цены.')
    locations=p.get('no_next_locations')
    if not isinstance(locations,list) or any(type(x) is not int or x<=0 for x in locations) or len(set(locations))!=len(locations):
        raise ValueError('Некорректные исключения следующих записей.')
    return data


BUSINESS_RULES=load_rules()
PARAMETERS=BUSINESS_RULES['parameters']
