"""Cache validated extraction only. Every execution still reads live Altegio data."""
import hashlib
import json
import time

from report_parser import BACKUP_MODEL, MODEL, SYSTEM, parse_report
from schemas import Report
from report_templates import parse_template


class CachedParser:
    def __init__(self, db, parser=parse_report):
        self.db, self.parser = db, parser
        db.execute('''CREATE TABLE IF NOT EXISTS parser_cache (
          key TEXT PRIMARY KEY, body TEXT, created REAL, hits INTEGER DEFAULT 0)''')
        # Scope includes the exact prompt, schema and models, so changed rules invalidate results.
        self.version = hashlib.sha256(json.dumps([SYSTEM, Report.model_json_schema(), MODEL, BACKUP_MODEL],
                                                 ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    async def __call__(self, text, *, owner, location, history=None, memories=None):
        # Learned terminology may change meaning: use the AI whenever relevant memories exist.
        direct = parse_template(text,history=history) if not memories else None
        if direct is not None:
            return direct
        source = [self.version, owner, location, text, history or [], memories or []]
        key = hashlib.sha256(json.dumps(source, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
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
