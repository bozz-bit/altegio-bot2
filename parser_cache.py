"""Cache validated extraction only. Every execution still reads live Altegio data."""
import hashlib
import json
import time

from report_parser import BACKUP_MODEL, MODEL, SYSTEM, parse_report
from schemas import Report
from report_templates import parse_template,SUPPORTED_MEMORIES


class CachedParser:
    def __init__(self, db, parser=parse_report):
        self.db, self.parser = db, parser
        db.execute('''CREATE TABLE IF NOT EXISTS parser_cache (
          key TEXT PRIMARY KEY, body TEXT, created REAL, hits INTEGER DEFAULT 0)''')
        db.execute('''CREATE TABLE IF NOT EXISTS parser_reviews (
          key TEXT PRIMARY KEY, body TEXT, reviewer TEXT, created REAL, hits INTEGER DEFAULT 0)''')
        # Scope includes the exact prompt, schema and models, so changed rules invalidate results.
        self.version = hashlib.sha256(json.dumps([SYSTEM, Report.model_json_schema(), MODEL, BACKUP_MODEL],
                                                 ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def key(self,text,owner,location,history=None,memories=None):
        source=[self.version,owner,location,text,history or [],memories or []]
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
        key=self.key(text,owner,location,history,memories)
        reviewed=self.db.execute('SELECT body FROM parser_reviews WHERE key=? AND created>?',(key,time.time()-30*86400)).fetchone()
        if reviewed:
            result=Report.model_validate(json.loads(reviewed[0])).model_dump()
            with self.db:self.db.execute('UPDATE parser_reviews SET hits=hits+1 WHERE key=?',(key,))
            return result
        # Only exact built-in terminology can bypass AI with memory present.
        # A future owner correction with the same trigger must still reach the AI.
        known=all(isinstance(m,dict) and m.get('kind')=='terminology' and
                  m.get('rule')==SUPPORTED_MEMORIES.get(m.get('trigger')) for m in (memories or []))
        direct = parse_template(text,history=history) if known else None
        if direct is not None:
            return direct
        row = self.db.execute('SELECT body FROM parser_cache WHERE key=? AND created>?', (key, time.time()-30*86400)).fetchone()
        if row:
            try:
                parsed = Report.model_validate(json.loads(row[0])).model_dump()
            except (ValueError, TypeError):
                pass
            else:
                with self.db:
                    self.db.execute('UPDATE parser_cache SET hits=hits+1 WHERE key=?', (key,))
                return parsed
        result = await self.parser(text, history=history, memories=memories)
        parsed = Report.model_validate(result).model_dump()
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO parser_cache VALUES (?,?,?,0)',
                            (key, json.dumps(parsed, ensure_ascii=False, separators=(',', ':')), time.time()))
            self.db.execute('DELETE FROM parser_cache WHERE created<?', (time.time()-30*86400,))
        return parsed
