"""Cache validated extraction only. Every execution still reads live Altegio data."""
import hashlib
import json
import time

from report_parser import BACKUP_MODEL, MODEL, SYSTEM, parse_report,apply_report_dates
from schemas import Report
from report_templates import parse_template,SUPPORTED_MEMORIES
from parser_wire import CompactReport,VERSION as WIRE_VERSION
from parser_instructions import REFERENCE_SYSTEM
from local_clarifications import patch_payment_method


class CachedParser:
    def __init__(self, db, parser=parse_report):
        self.db, self.parser = db, parser
        db.execute('''CREATE TABLE IF NOT EXISTS parser_cache (
          key TEXT PRIMARY KEY, body TEXT, created REAL, hits INTEGER DEFAULT 0)''')
        db.execute('''CREATE TABLE IF NOT EXISTS parser_reviews (
          key TEXT PRIMARY KEY, body TEXT, reviewer TEXT, created REAL, hits INTEGER DEFAULT 0)''')
        # Scope includes the exact prompt, schema and models, so changed rules invalidate results.
        self.version = hashlib.sha256(json.dumps([SYSTEM, Report.model_json_schema(), MODEL, BACKUP_MODEL,WIRE_VERSION,CompactReport.model_json_schema()],
                                                 ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        # This specific change only compresses transport; canonical facts stay the
        # same. A later prompt edit automatically disables the compatibility read.
        unchanged=hashlib.sha256(SYSTEM.encode()).hexdigest()=='48cdb9ba30659ccbfb703a7608ff87704ad21c111d0fabfa5e49a9b8a8553046'
        self.legacy_version=hashlib.sha256(json.dumps([REFERENCE_SYSTEM,Report.model_json_schema(),MODEL,BACKUP_MODEL],
             ensure_ascii=False,sort_keys=True).encode()).hexdigest() if unchanged else None

    def key(self,text,owner,location,history=None,memories=None,*,version=None):
        source=[version or self.version,owner,location,text,history or [],memories or []]
        return hashlib.sha256(json.dumps(source,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

    def remember_reviewed(self,text,parsed,*,owner,location,reviewer,history=None,memories=None):
        validated=Report.model_validate(parsed).model_dump()
        if not reviewer or len(reviewer)>100:
            raise ValueError('Укажите источник проверенного разбора.')
        key=self.key(text,owner,location,history,memories)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO parser_reviews VALUES (?,?,?,?,0)',
                            (key,json.dumps(validated,ensure_ascii=False),reviewer,time.time()))

    async def __call__(self, text, *, owner, location, history=None, memories=None):
        def dated(value):
            return Report.model_validate(apply_report_dates(value,[*(history or []),{'role':'user','content':text}])).model_dump()
        key=self.key(text,owner,location,history,memories)
        legacy=self.key(text,owner,location,history,memories,version=self.legacy_version) if self.legacy_version else None
        if legacy and legacy!=key:
            # Preserve the original scope and expiry, including the review author.
            with self.db:
                for table,columns in (('parser_reviews','body,reviewer,created,hits'),('parser_cache','body,created,hits')):
                    old=self.db.execute(f'SELECT {columns} FROM {table} WHERE key=? AND created>?',(legacy,time.time()-30*86400)).fetchone()
                    if old:
                        try:Report.model_validate(json.loads(old[0]))
                        except (ValueError,TypeError):continue
                        self.db.execute(f'INSERT OR IGNORE INTO {table}(key,{columns}) VALUES('+','.join('?' for _ in range(len(old)+1))+')',(key,*old))
        reviewed=self.db.execute('SELECT body FROM parser_reviews WHERE key=? AND created>?',(key,time.time()-30*86400)).fetchone()
        if reviewed:
            result=Report.model_validate(json.loads(reviewed[0])).model_dump()
            with self.db:self.db.execute('UPDATE parser_reviews SET hits=hits+1 WHERE key=?',(key,))
            return dated(result)
        # Only exact built-in terminology can bypass AI with memory present.
        # A future owner correction with the same trigger must still reach the AI.
        known=all(isinstance(m,dict) and m.get('kind')=='terminology' and
                  m.get('rule')==SUPPORTED_MEMORIES.get(m.get('trigger')) for m in (memories or []))
        if known and history and len(history)%2==0 and history[-2].get('role')=='user' and history[-1].get('role')=='assistant':
            previous_key=self.key(history[-2]['content'],owner,location,history[:-2],memories)
            for table in ('parser_reviews','parser_cache'):
                previous=self.db.execute(f'SELECT body FROM {table} WHERE key=? AND created>?',(previous_key,time.time()-30*86400)).fetchone()
                if not previous:continue
                try:patched=patch_payment_method(text,history[-1]['content'],json.loads(previous[0]))
                except (ValueError,TypeError):patched=None
                if patched is not None:
                    patched=dated(patched)
                    with self.db:
                        self.db.execute('INSERT OR REPLACE INTO parser_cache VALUES (?,?,?,0)',(key,json.dumps(patched,ensure_ascii=False),time.time()))
                        self.db.execute(f'UPDATE {table} SET hits=hits+1 WHERE key=?',(previous_key,))
                    return patched
        direct = parse_template(text,history=history) if known else None
        if direct is not None:
            return dated(direct)
        row = self.db.execute('SELECT body FROM parser_cache WHERE key=? AND created>?', (key, time.time()-30*86400)).fetchone()
        if row:
            try:
                parsed = Report.model_validate(json.loads(row[0])).model_dump()
            except (ValueError, TypeError):
                pass
            else:
                with self.db:
                    self.db.execute('UPDATE parser_cache SET hits=hits+1 WHERE key=?', (key,))
                return dated(parsed)
        result = await self.parser(text, history=history, memories=memories)
        parsed = dated(result)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO parser_cache VALUES (?,?,?,0)',
                            (key, json.dumps(parsed, ensure_ascii=False, separators=(',', ':')), time.time()))
            self.db.execute('DELETE FROM parser_cache WHERE created<?', (time.time()-30*86400,))
        return parsed
