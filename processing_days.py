"""A single chronological queue across the owner's locations, without AI."""
import hashlib
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from report_watch import report_candidate
from locations import LOCATIONS
from closing_policy import report_send_day


class ProcessingDays:
    def __init__(self,queue):
        self.queue,self.db=queue,queue.db
        self.db.execute('''CREATE TABLE IF NOT EXISTS auto_day_completion(
          owner INTEGER,day TEXT,signature TEXT,verified REAL,message INTEGER,PRIMARY KEY(owner,day))''')
        if 'message' not in {r[1] for r in self.db.execute('PRAGMA table_info(auto_day_completion)')}:
            self.db.execute('ALTER TABLE auto_day_completion ADD COLUMN message INTEGER')
        self.db.execute('''CREATE TABLE IF NOT EXISTS manual_processing_days(
          owner INTEGER,day TEXT,declared REAL,PRIMARY KEY(owner,day))''')

    def hand_over(self,owner,day,now):
        """Only on the owner's explicit instruction; never declare visits completed."""
        datetime.strptime(day,'%Y-%m-%d')
        with self.db:self.db.execute('INSERT OR REPLACE INTO manual_processing_days VALUES(?,?,?)',(owner,day,now))

    def is_manual(self,owner,day):
        return self.db.execute('SELECT 1 FROM manual_processing_days WHERE owner=? AND day=?',(owner,day)).fetchone() is not None

    def cases(self,owner,day=None):
        ids=self.db.execute('SELECT id FROM auto_cases WHERE owner=?'+(' AND day=?' if day else '')+' ORDER BY id',
                            (owner,day) if day else (owner,)).fetchall()
        return [case for key, in ids if self.in_scope(case:=self.queue.case(key))]

    def in_scope(self,case):
        if case['location'] not in LOCATIONS:return False
        if not self.queue.inbox.location_enabled(case['owner'],case['location']):return False
        if case['watch_id'] is None:return True
        row=self.db.execute('''SELECT r.group_id FROM watch_reports r JOIN watch_groups g ON g.group_id=r.group_id
           WHERE r.id=? AND r.owner=? AND r.location=? AND g.owner=r.owner AND g.location=r.location''',
           (case['watch_id'],case['owner'],case['location'])).fetchone()
        return bool(row and self.queue.inbox.in_scope(case['owner'],row[0],case['location']))

    def unimported_days(self,owner):
        rows=self.db.execute('''SELECT r.group_id,r.location,r.body,r.source_date FROM watch_reports r
          JOIN watch_groups g ON g.group_id=r.group_id LEFT JOIN auto_cases c ON c.watch_id=r.id
          WHERE r.owner=? AND g.owner=r.owner AND g.location=r.location AND c.id IS NULL AND r.state<>'dismissed' ''',(owner,)).fetchall()
        result=set();tz=ZoneInfo(os.getenv('BUSINESS_TIMEZONE','Asia/Qyzylorda'))
        for group,location,body,stamp in rows:
            if location not in LOCATIONS or not self.queue.inbox.in_scope(owner,group,location) or not report_candidate(body):continue
            source=report_send_day(stamp,tz)
            try:source=self.queue.report_day(body,source)
            except ValueError:pass  # An invalid report still blocks its receive day until clarified.
            result.add(source.isoformat())
        return result

    def groups(self,owner):
        locked=self.db.execute('SELECT locked FROM watch_scope_settings WHERE owner=?',(owner,)).fetchone()
        if locked and locked[0]:
            return self.db.execute('''SELECT p.group_id,p.location,g.enabled,s.enabled,w.checked,w.caught_up,
               g.owner,g.location FROM watch_scope p
               LEFT JOIN watch_groups g ON g.group_id=p.group_id
               LEFT JOIN watch_settings s ON s.owner=p.owner LEFT JOIN watch_scans w ON w.group_id=p.group_id
               WHERE p.owner=? AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=p.owner AND i.location=p.location) ORDER BY p.group_id''',(owner,)).fetchall()
        return self.db.execute('''SELECT g.group_id,g.location,g.enabled,s.enabled,w.checked,w.caught_up,g.owner,g.location
            FROM watch_groups g LEFT JOIN watch_settings s ON s.owner=g.owner
            LEFT JOIN watch_scans w ON w.group_id=g.group_id WHERE g.owner=? AND NOT EXISTS(SELECT 1 FROM ignored_locations i WHERE i.owner=g.owner AND i.location=g.location) ORDER BY g.group_id''',(owner,)).fetchall()

    def signature(self,owner,day):
        groups=[(r[0],r[1],r[2],r[3],r[6],r[7]) for r in self.groups(owner)]
        cases=[(c['id'],c['location'],c['watch_id']) for c in self.cases(owner,day)]
        return hashlib.sha256(json.dumps([groups,cases],sort_keys=True).encode()).hexdigest()

    def finished(self,owner,day):
        cases=self.cases(owner,day)
        if day in self.unimported_days(owner) or any(c['state']!='done' for c in cases):return False
        row=self.db.execute('SELECT signature FROM auto_day_completion WHERE owner=? AND day=?',(owner,day)).fetchone()
        return bool(row and row[0]==self.signature(owner,day))

    def blocking_day(self,owner,target):
        prior={c['day'] for c in self.cases(owner) if c['day']<target}|{d for d in self.unimported_days(owner) if d<target}
        for day in sorted(prior):
            if not self.is_manual(owner,day) and not self.finished(owner,day):return day
        return None

    def allowed(self,case):
        # Owner rule 11.12: reports close automatically as they arrive; an unresolved earlier day
        # (questions to admins) no longer holds back later days. Handed-over days stay skipped.
        return self.in_scope(case) and not self.is_manual(case['owner'],case['day'])

    def current(self,owner):
        for day in sorted({c['day'] for c in self.cases(owner)}|self.unimported_days(owner)):
            if not self.is_manual(owner,day) and not self.finished(owner,day):return day
        return None

    def all_done(self,owner,day):
        if self.is_manual(owner,day):return False
        cases=self.cases(owner,day)
        return bool(cases) and day not in self.unimported_days(owner) and all(c['state']=='done' for c in cases)

    def complete(self,owner,day,signature,now):
        if not self.all_done(owner,day) or signature!=self.signature(owner,day):return False
        with self.db:self.db.execute('INSERT OR REPLACE INTO auto_day_completion(owner,day,signature,verified) VALUES(?,?,?,?)',(owner,day,signature,now))
        return True
