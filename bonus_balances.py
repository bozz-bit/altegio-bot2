"""Keep verified bonus totals stable across future visits; never add sessions in Altegio."""
import re
import time
from business_policy import PARAMETERS


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS membership_bonus_totals(
        location INTEGER,client INTEGER,membership INTEGER,nominal INTEGER,total INTEGER,updated REAL,
        PRIMARY KEY(location,client,membership))''')


def load_known_bonuses(store,alt,client,quote=None):
    schema(store.db)
    known={mid:total for mid,total in store.db.execute('SELECT membership,total FROM membership_bonus_totals WHERE location=? AND client=?',(alt.location_id,client))}
    for p in (quote or {}).get('payments',[]):
        if p.get('kind')=='pay_membership' and p.get('bonus_visits'):
            mid=p['method']['loyalty_abonement_id']
            if mid in known and known[mid]!=p['total']:raise ValueError('Изменилось подтверждённое число бонусных сеансов.')
            known[mid]=p['total']
    alt._membership_bonus_totals=known


def remember_bonuses(store,alt,client,quote):
    for p in (quote or {}).get('payments',[]):
        bonus=p.get('bonus_visits',0)
        if p.get('kind')!='pay_membership' or not bonus:continue
        nominal,total=p['nominal_total'],p['total']
        if not 0<bonus<=PARAMETERS['automatic_bonus_visits'] or total!=nominal+bonus:
            raise ValueError('Бонусный остаток не подтверждён.')
        schema(store.db);mid=p['method']['loyalty_abonement_id']
        old=store.db.execute('SELECT nominal,total FROM membership_bonus_totals WHERE location=? AND client=? AND membership=?',(alt.location_id,client,mid)).fetchone()
        if old and old!=(nominal,total):raise ValueError('Изменился тип или общее число сеансов бонусного абонемента.')
        with store.db:store.db.execute('INSERT OR REPLACE INTO membership_bonus_totals VALUES(?,?,?,?,?,?)',(alt.location_id,client,mid,nominal,total,time.time()))


def clinic_visit_number(messages):
    source=next((m['content'] for m in messages if m['role']=='user'),'')
    lines=[line for line in source.splitlines() if not re.match(r'^\s*след',line,re.I)]
    generic=any(re.fullmatch(r'\s*(?:(?:первое|второе|третье|четв[её]ртое|пятое|\d+)\s*посещение|посещение\s*:?\s*\d+)\s*',line,re.I) for line in lines)
    explicit=any(re.search(r'^\s*(?:\d+\s*сеанс|сеанс\s*:?\s*\d+|процедура\s+по\s+сч[её]ту)',line,re.I) for line in lines)
    return generic and not explicit
