# tools/ron_burgundy/ron_control.py
from __future__ import annotations
__version__ = '1.13.0'
"""Pi-authoritative, restart-safe event cache and low-bandwidth HotBot outbox.

Independent of ADB and OCR, so network failures cannot stall game navigation.
"""
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from event_rules import canonical, match
import event_reminders
from event_planner import plan, daily_reset_notices, alliance_plan_notices, lead_due, battle_slot_notices
from event_intelligence import task_battle_slots, plan_leads

LOG=logging.getLogger('ron.control')
ALLOWED_JOBS={'calendar','mail','task_list','chat','help','notice','personal','chat_send','help_control','monitor_control'}
DEFAULT_SCHEDULE={
  'calendar': {'enabled':True,'utc_hour':0,'utc_minute':5,'cadence':'daily'},
  'mail': {'enabled':True,'utc_minute':0,'cadence':'hourly'},
  'task_list': {'enabled':True,'cadence':'hybrid','utc_hours':[1,7,13,19],'utc_minute':15},
  'chat': {'enabled':True,'cadence':'periodic','interval_seconds':300},
  'help': {'enabled':False,'cadence':'periodic','interval_seconds':600},
  'notice': {'enabled':True,'cadence':'every_other_hour','utc_minute':20},
  'personal': {'enabled':False,'cadence':'trigger'},
}

def now_utc(): return datetime.now(timezone.utc).isoformat()

class ControlStore:
    def __init__(self, path:Path):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.db=sqlite3.connect(str(path), check_same_thread=False, timeout=20)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS observed(id TEXT PRIMARY KEY,title TEXT,body TEXT,changed_utc TEXT);
        CREATE TABLE IF NOT EXISTS alerts(name TEXT PRIMARY KEY,enabled INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS outbound(id TEXT PRIMARY KEY,body TEXT NOT NULL,created_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS inbound(id TEXT PRIMARY KEY,kind TEXT NOT NULL,status TEXT NOT NULL,created_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS research(name TEXT PRIMARY KEY,body TEXT NOT NULL,created_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reminders(id TEXT PRIMARY KEY,created_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS wos_commands(verb TEXT PRIMARY KEY,seen_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_seen(id TEXT PRIMARY KEY,seen_utc TEXT NOT NULL);
        ''')
        # Additive migration: never discard queued jobs or older saved state.
        fields = {row[1] for row in self.db.execute('PRAGMA table_info(inbound)')}
        if 'payload' not in fields:
            self.db.execute("ALTER TABLE inbound ADD COLUMN payload TEXT NOT NULL DEFAULT '{}'")
        self.db.commit()
        # A WoS message with a started send is never replayed after a restart.
        with self.lock:
            interrupted = list(self.db.execute(
                "SELECT id,kind FROM inbound WHERE status='running'"))
            for ident, kind in interrupted:
                state = 'uncertain' if kind == 'chat_send' else 'failed'
                self.db.execute('UPDATE inbound SET status=? WHERE id=?', (state,ident))
                self.queue('status', {'job_id': ident, 'status': state,
                       'detail': 'Pi service restarted during the send' if kind == 'chat_send'
                       else 'Pi service restarted during the scan'},
                       'receipt_'+ident+'_interrupted')
            self.db.commit()
    def setting(self,key,default=None):
        with self.lock:
            row=self.db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            value=json.loads(row[0]) if row else default
            if key=='schedules' and isinstance(value,dict):
                # Choices made on the Pi dashboard win over HotBot's copy, which is
                # re-downloaded every few seconds and would otherwise undo them.
                over=self.db.execute("SELECT value FROM settings WHERE key='schedule_overrides'").fetchone()
                over=json.loads(over[0]) if over else {}
                if isinstance(over,dict) and over:
                    value=json.loads(json.dumps(value))
                    for kind,changes in over.items():
                        if kind in value and isinstance(value[kind],dict) and isinstance(changes,dict):
                            value[kind].update(changes)
            return value
    def put_setting(self,key,value):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(key,json.dumps(value,sort_keys=True)))
            self.db.commit()
    def override_schedule(self,kind,**changes):
        """Remember a local dashboard schedule choice that HotBot syncs cannot undo."""
        with self.lock:
            row=self.db.execute("SELECT value FROM settings WHERE key='schedule_overrides'").fetchone()
            over=json.loads(row[0]) if row else {}
            over.setdefault(kind,{}).update(changes)
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('schedule_overrides',json.dumps(over,sort_keys=True)))
            self.db.commit()
    def set_alert(self,name,enabled):
        if not name or len(name)>110 or type(enabled) is not bool:raise ValueError('Invalid alert setting')
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO alerts VALUES (?,?)',(name,int(enabled)))
            self.db.commit()
    def enabled(self,name):
        from event_rules import alerts_catalog
        defaults={x['name']:x.get('default_alert',False) for x in alerts_catalog()}
        with self.lock:
            row=self.db.execute('SELECT enabled FROM alerts WHERE name=?',(name,)).fetchone()
        return bool(row[0]) if row else bool(defaults.get(name,False))
    def alert_list(self):
        from event_rules import alerts_catalog
        with self.lock:
            extra=[x[0] for x in self.db.execute('SELECT name FROM alerts')]
            extras=[x[0] for x in self.db.execute('SELECT DISTINCT title FROM observed')]
        names=set(x['name'] for x in alerts_catalog())|set(extra)|set(extras)|set(k for k in self.setting('rules',{}) if not str(k).startswith('__'))
        return [{'name':name,'enabled':self.enabled(name)} for name in sorted(names)]
    def reminder_plan(self,now=None):
        """Read-only schedule of the adjustable event reminders (dashboard + Discord status)."""
        now=now or datetime.now(timezone.utc)
        rules=self.setting('rules',{})
        cfg=event_reminders.config(rules)
        return {'config':cfg,'upcoming':event_reminders.preview(self.cache(500),rules,now)[:40]}
    def queue(self,kind,body,ident=None):
        if kind not in {'event','reminder','status','task','mail','research','notification','plan_proposal','chat','capabilities','rescue'}: raise ValueError('bad kind')
        payload={'kind':kind,'data':body}
        raw=json.dumps(payload,sort_keys=True,ensure_ascii=False)
        ident=ident or hashlib.sha256(raw.encode()).hexdigest()[:32]
        with self.lock:
            self.db.execute('INSERT OR IGNORE INTO outbound VALUES (?,?,?)',(ident,raw,now_utc()))
            self.db.commit()
        return ident
    def pending(self,limit=10):
        with self.lock:
            return [{'id':i,**json.loads(b)} for i,b in self.db.execute('SELECT id,body FROM outbound ORDER BY created_utc LIMIT ?',(limit,))]
    def ack(self,ids):
        with self.lock:
            self.db.executemany('DELETE FROM outbound WHERE id=?',[(i,) for i in ids if isinstance(i,str)])
            self.db.commit()
    def cache(self,limit=80):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute("SELECT body FROM observed WHERE id NOT LIKE 'task_%' AND id NOT LIKE 'mail_%' ORDER BY changed_utc DESC LIMIT ?",(limit,))]
    def consider_plan_text(self, source: str, text: str) -> int:
        """OCR candidate, never auto-publish untrusted BiA/SvS instructions."""
        count=0
        for proposal in plan_leads(text,source):
            self.queue('plan_proposal',proposal,proposal['id'])
            count+=1
        return count

    def observe_task_battles(self, text: str, *, observed=None) -> list[dict]:
        """Preserve independently selected Task List battle slots for each legion."""
        slots=task_battle_slots(text,now=observed)
        changed=[]
        for slot in slots:
            key=slot['title']+'|'+str(slot['legion'])
            ident='slot_'+hashlib.sha256(key.encode()).hexdigest()[:32]
            with self.lock:
                prior=self.db.execute('SELECT body FROM observed WHERE id=?',(ident,)).fetchone()
                prev=json.loads(prior[0]) if prior else None
                if prev and prev.get('start_utc')==slot['start_utc']:
                    continue
                self.db.execute('INSERT OR REPLACE INTO observed VALUES (?,?,?,?)',
                                (ident,slot['title'],json.dumps(slot),now_utc()))
                self.db.commit()
            changed.append(slot)
            side='Legion '+str(slot['legion']) if slot['legion'] else 'Battle'
            note={'title':slot['title'], 'summary':f'{slot["title"]} — {side}: confirmed Task List start {slot["start_utc"]} UTC. Prepare before the battle.',
                  'action_required':True, 'source':'task_list_utc', 'start_utc':slot['start_utc'],
                  'legion':slot['legion'],'event_rule':True}
            # Do not announce an unchanged slot more than once per battle date.
            signature=hashlib.sha256((key+'|'+slot['start_utc']).encode()).hexdigest()[:32]
            self.queue('notification',note,'slot_notice_'+signature)
        return changed

    def observe_text(self,kind,title,text):
        """Compare OCR snapshots; never post every line as an individual message."""
        if kind not in ('task','mail') or not title or not isinstance(text,str):return False
        if kind=='task':self.observe_task_battles(text)
        if kind=='mail' and title=='Alliance Mail':self.consider_plan_text('alliance_mail',text)
        import re
        normalized='\n'.join(line.strip() for line in text.splitlines()
                 if line.strip() and not re.search(r'UTC\s*20\d{2}|\b\d{2}:\d{2}:\d{2}\b',line,re.I))
        if len(normalized)<30 or len(normalized)>8000:return False
        ident=kind+'_'+hashlib.sha256(title.casefold().encode()).hexdigest()[:24]
        hashval=hashlib.sha256(normalized.encode()).hexdigest()
        with self.lock:
            old=self.db.execute('SELECT body FROM observed WHERE id=?',(ident,)).fetchone()
            if old:
                try: oldval=json.loads(old[0]).get('digest')
                except ValueError:oldval=None
                if oldval==hashval:return False
            payload={'title':title,'kind':kind,'digest':hashval,'summary':normalized[:1200], 'changed_utc':now_utc()}
            self.db.execute('INSERT OR REPLACE INTO observed VALUES (?,?,?,?)',
                            (ident,title,json.dumps(payload),now_utc()))
            self.db.commit()
        self.queue(kind,payload,kind+'_'+hashval[:32])
        return True
    def observe(self,events):
        """Return changed records only. Never infer timestamp from an OCR guess."""
        changed=[]
        for item in events:
            if not isinstance(item,dict):continue
            title,rule=match(item.get('title',''))
            rule.update(self.setting('rules',{}).get(title,{}))
            if not title or len(title)>110:continue
            # Time provenance is mandatory. Older releases sometimes treated the
            # left edge of a calendar week as an exact event start. Never
            # upgrade those legacy timestamps to confirmed data automatically.
            verified=(item.get('status')=='times_from_popup' and
                      item.get('time_evidence')=='detail_popup' and
                      isinstance(item.get('start_utc'),str) and
                      isinstance(item.get('end_utc'),str))
            start=item.get('start_utc') if verified else None
            end=item.get('end_utc') if verified else None
            visible=item.get('visible_start_date')
            # Only apply documented durations to observed start dates, NOT guessed start hours.
            if not end and rule.get('days') and visible:
                try:
                    start_date=datetime.strptime(visible[:10],'%Y-%m-%d').date()
                    end=(start_date+timedelta(days=rule['days'])).isoformat()+'T00:00:00+00:00'
                except (ValueError,TypeError):end=None
            normalized={
              'title':title,'start_utc':start if isinstance(start,str) else None,
              'end_utc':end if isinstance(end,str) else None,
              'visible_start_date':visible if isinstance(visible,str) else None,
              'visible_end_date':item.get('visible_end_date'),
              'recognition':item.get('recognition',0),
              'bar_clipped_left':item.get('bar_clipped_left',True),
              'bar_starts_here':item.get('bar_starts_here',False),
              'status':'times_from_popup' if verified else ('visible_days_only' if visible else 'needs_review'),
              'time_evidence':'detail_popup' if verified else 'calendar_grid',
              'duration_source':'rule' if not item.get('end_utc') and rule.get('days') and end else 'game',
              'kind':rule.get('kind','unknown'),
              'default_alert':bool(rule.get('default_alert',False)),
              # A real OCR capture time is necessary to identify fresh verified
              # observations without confusing the event date with capture age.
              'observed_utc':item.get('observed_utc') if isinstance(item.get('observed_utc'),str) else None,
            }
            # Named events can recur. Date segment keeps runs distinct.
            start_id=normalized['visible_start_date'] or (normalized['start_utc'] or '')[:10]
            if not start_id:
                try:
                    seen=datetime.fromisoformat(str(item.get('observed_utc','')).replace('Z','+00:00')).date()
                    start_id=(seen-timedelta(days=seen.weekday())).isoformat()
                except ValueError:continue
            key=hashlib.sha256((canonical(title)+'|'+start_id).encode()).hexdigest()[:32]
            json_text=json.dumps(normalized,sort_keys=True,ensure_ascii=False)
            with self.lock:
                previous=self.db.execute('SELECT body FROM observed WHERE id=?',(key,)).fetchone()
                if previous:
                    old=json.loads(previous[0])
                    # Preserve a precise popup value if noisy OCR provides a weaker replacement.
                    if old.get('status')=='times_from_popup' and normalized['status']!='times_from_popup':
                        continue
                    # Re-observing identical data should refresh its capture
                    # provenance without issuing a duplicate Discord alert.
                    if {k:v for k,v in old.items() if k!='observed_utc'} == {
                            k:v for k,v in normalized.items() if k!='observed_utc'}:
                        if old.get('observed_utc') != normalized['observed_utc']:
                            self.db.execute('UPDATE observed SET body=?,changed_utc=? WHERE id=?',
                                (json_text,now_utc(),key))
                            self.db.commit()
                        continue
                self.db.execute('INSERT OR REPLACE INTO observed VALUES (?,?,?,?)',(key,title,json_text,now_utc()))
                self.db.commit()
            changed.append(normalized)
            # Capture age is distinct from the schedule time. Do not turn a
            # replayed historical calendar screenshot into a fresh alert.
            notification=dict(normalized)
            if isinstance(item.get('observed_utc'),str):
                notification['observed_utc']=item['observed_utc']
            self.queue('event',notification,'event_'+hashlib.sha256((key+json_text).encode()).hexdigest()[:32])
        return changed
    def due_reminders(self,now=None):
        """Per-event and 15-minute-ish closing reminders, idempotent after restart."""
        now=now or datetime.now(timezone.utc)
        count=0
        for row in self.cache(200):
            name,rule=match(row.get('title',''))
            rule.update(self.setting('rules',{}).get(name,{}))
            if not rule.get('spend_currency') or not row.get('end_utc'):
                continue
            # Actual shop deadlines must be validated from an in-game popup.
            # A duration inferred from a partially-visible Calendar bar is not enough.
            if (row.get('status')!='times_from_popup' or row.get('duration_source')!='game'
                    or row.get('time_evidence')!='detail_popup'):
                continue
            alert_name=name+' — spend reminder'
            if not self.enabled(alert_name):continue
            try:
                end=datetime.fromisoformat(row['end_utc'].replace('Z','+00:00'))
                if end.tzinfo is None:continue
                # HotBot's /ron rule sets reminder_hours_before_end; honour both spellings.
                lead=rule.get('reminder_minutes_before_end')
                if lead is None and rule.get('reminder_hours_before_end') is not None:
                    lead=float(rule['reminder_hours_before_end'])*60
                when=lead_due(end,alert_name,end.date().isoformat(),'currency_last_call',
                              minutes=int(lead if lead is not None else 15))
            except (ValueError,TypeError):continue
            if when<=now<=end:
                data={'title':alert_name,'event':name,'end_utc':end.isoformat(),
                      'currency':rule['spend_currency'],'kind':'shop',
                      'expiry_confirmed':True}
                ident='remind_'+hashlib.sha256((alert_name+'|'+end.isoformat()).encode()).hexdigest()[:32]
                with self.lock:
                    existing=self.db.execute('SELECT 1 FROM reminders WHERE id=?',(ident,)).fetchone()
                    if existing:continue
                    self.db.execute('INSERT INTO reminders VALUES (?,?)',(ident,now_utc()))
                    self.db.commit()
                # The outbound row is inserted in the same durable local database.
                self.queue('reminder',data,ident)
                count+=1
        # Event-specific knowledge is entirely modular. New event files are
        # discovered by event_rules without touching this control loop.
        # The planner considers the Calendar plus fixed published durations,
        # not the Task List for sign-up and final-reset deadlines.
        for row in self.cache(500):
            for notice in plan(row, now=now):
                if not self.enabled(notice['data']['title']):
                    continue
                with self.lock:
                    exists = self.db.execute(
                        'SELECT 1 FROM reminders WHERE id=?', (notice['id'],)).fetchone()
                    if exists:
                        continue
                    # Queue the notice and its duplicate guard in one SQLite
                    # transaction, so a service restart can't lose the alert.
                    self.db.execute('INSERT INTO reminders VALUES (?,?)',
                                    (notice['id'], now_utc()))
                    self.db.execute('INSERT OR IGNORE INTO outbound VALUES (?,?,?)',
                                    (notice['id'], json.dumps({
                                        'kind': notice['kind'], 'data': notice['data']},
                                        sort_keys=True, ensure_ascii=False), now_utc()))
                    self.db.commit()
                count += 1
        # Daily checks and approved alliance plans do not require a calendar OCR
        # screenshot every midnight. Use the same durable outbox/reminder keys.
        extra = [(notice,None) for row in self.cache(500) for notice in
                 battle_slot_notices(row,now=now) if self.enabled(row.get('title',''))]
        rules_now=self.setting('rules',{})
        rows_now=self.cache(500)
        ends,briefing,store_notes=event_reminders.all_notices(rows_now,rules_now,now)
        extra += [(notice,None) for notice in event_reminders.with_store_lines(
            daily_reset_notices(now=now,enabled=self.setting('daily_alerts',{})),store_notes)]
        # Adjustable "ends in 24 h / 1 h" and store reminders, plus the daily briefing.
        extra += [(notice,None) for notice in ends if self.enabled(notice['data'].get('event',''))]
        if briefing:extra.append((briefing,None))
        # Preserve server separation; never broadcast Tanke's private plan
        # from one Discord guild into another.
        plans_by_guild=self.setting('plans_by_guild',{})
        if isinstance(plans_by_guild,dict) and plans_by_guild:
            for gid, guild_plans in plans_by_guild.items():
                if not str(gid).isdigit() or not isinstance(guild_plans,dict):continue
                extra.extend((notice,int(gid)) for notice in
                             alliance_plan_notices(guild_plans,now=now))
        else:
            extra.extend((notice,None) for notice in
                         alliance_plan_notices(self.setting('plans',{}),now=now))
        for notice,gid in extra:
            ident = notice['id'] + ('_g'+str(gid) if gid is not None else '')
            with self.lock:
                if self.db.execute('SELECT 1 FROM reminders WHERE id=?', (ident,)).fetchone():
                    continue
                payload={'kind':notice['kind'],'data':notice['data']}
                if gid is not None:payload['guild_id']=gid
                self.db.execute('INSERT INTO reminders VALUES (?,?)',(ident,now_utc()))
                self.db.execute('INSERT OR IGNORE INTO outbound VALUES (?,?,?)',
                                (ident,json.dumps(payload,sort_keys=True,ensure_ascii=False),now_utc()))
                self.db.commit()
            count += 1
        return count
    def seed_event_guides(self, limit=8):
        """Publish the bundled, versionable event playbooks to the Discord cache.

        This uses no OpenAI API or paid external service. The notes come from
        events/*.py, and newly added event modules are discovered automatically.
        The outbox is persisted before any remote acknowledgement.
        """
        from event_rules import RULES, event_names
        event_names()  # Refresh the registry when a new plugin was installed.
        prepared = 0
        for title, rule in sorted(RULES.items()):
            source = str(rule.get('source') or '').strip()
            parts = [f'**{title}**', 'What it is: '+str(rule.get('summary') or ''),
                     'What matters: '+str(rule.get('action') or '')]
            phases = rule.get('phase_model')
            if isinstance(phases, dict):
                parts.append('Known phase lengths: '+str(phases.get('voting_days'))
                   +'d voting, '+str(phases.get('registration_days'))+'d registration, '
                   +str(phases.get('matchmaking_days'))+'d matchmaking. '
                   +'Battle slots vary by legion and must be confirmed in game.')
            if rule.get('days'):
                parts.append(f'Published duration: {rule["days"]} day(s); in-game dates govern this cycle.')
            if rule.get('carryover'):
                parts.append('Carryover: '+str(rule['carryover']))
            guide='\n'.join(parts)[:4500]
            with self.lock:
                previous=self.db.execute('SELECT body FROM research WHERE name=?',(title,)).fetchone()
                if previous and previous[0]==guide:
                    continue
                # Preserve a previously web-researched guide: don't replace it
                # unless this entry was previously generated by this catalogue.
                if previous and not previous[0].startswith('**'+title+'**\nWhat it is:'):
                    continue
                self.db.execute('INSERT OR REPLACE INTO research VALUES (?,?,?)',
                                (title, guide, now_utc()))
                payload=json.dumps({'kind':'research','data':{
                    'title':title, 'summary':guide, 'source':source}},
                    sort_keys=True, ensure_ascii=False)
                ident='guide_'+hashlib.sha256((title+'|'+payload).encode()).hexdigest()[:32]
                self.db.execute('INSERT OR IGNORE INTO outbound VALUES (?,?,?)',
                                (ident,payload,now_utc()))
                self.db.commit()
                prepared+=1
            if prepared >= limit:
                break
        return prepared

    def put_research(self,title,result):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO research VALUES (?,?,?)',(title,str(result)[:5000],now_utc()))
            self.db.commit()
    def pending_research(self):
        # Both familiar and newly discovered event titles need researched
        # guidance. Built-in event rules are not research summaries.
        with self.lock:
            rows=list(self.db.execute("SELECT DISTINCT title FROM observed WHERE id NOT LIKE 'task_%' AND id NOT LIKE 'mail_%' ORDER BY changed_utc DESC"))
            found={str(x[0]).casefold() for x in self.db.execute('SELECT name FROM research')}
        return next((name for (name,) in rows if name.casefold() not in found),None)
    def research_list(self):
        with self.lock:
            return [{'name':name,'result':body} for name,body in self.db.execute('SELECT name,body FROM research ORDER BY created_utc DESC LIMIT 50')]
    def observe_chat(self, line: str, observed_utc: str) -> bool:
        """Buffer each recognisable OCR line once per UTC day, across restarts.

        The Pi does not interpret chat commands, choose replies, or post to WoS.
        All chat policy and the conversation live in GitHub's Discord cog.
        """
        import re
        if not isinstance(line,str) or not isinstance(observed_utc,str):return False
        cleaned=' '.join(line.split())
        if not (4 <= len(cleaned) <= 250 if cleaned.startswith('!')
                else 9 <= len(cleaned) <= 250):return False
        try:
            stamp=datetime.fromisoformat(observed_utc.replace('Z','+00:00'))
            if stamp.tzinfo is None:return False
            # Do not upload old OCR captures as if they were live chat.
            if abs((datetime.now(timezone.utc)-stamp).total_seconds())>600:return False
        except (ValueError,TypeError):return False
        normalized=re.sub(r'\s+', ' ', cleaned).casefold()
        window=stamp.date().isoformat()
        if cleaned.startswith('!'):
            # Commands may legitimately be typed again; dedupe per 5-minute window.
            window+=stamp.strftime('T%H')+str(stamp.minute//5)
        ident='chat_'+hashlib.sha256((window+'|'+normalized).encode()).hexdigest()[:32]
        with self.lock:
            inserted=self.db.execute('INSERT OR IGNORE INTO chat_seen VALUES (?,?)',
                                     (ident,observed_utc)).rowcount
            if not inserted:return False
            self.queue('chat', {'text':cleaned,'observed_utc':observed_utc,'source':'alliance_chat'}, ident)
            # Bounded persistent dedup history. Archive is not game-chat history.
            self.db.execute('DELETE FROM chat_seen WHERE id NOT IN '
                            '(SELECT id FROM chat_seen ORDER BY seen_utc DESC LIMIT 1200)')
            self.db.commit()
        return True

    def incoming(self,jobs):
        for j in jobs:
            if not isinstance(j,dict) or j.get('kind') not in ALLOWED_JOBS or not isinstance(j.get('id'),str):continue
            if len(j['id'])>90:continue
            payload={}
            if j['kind']=='chat_send':
                text=j.get('text')
                expiry=j.get('expires_utc')
                if (not isinstance(text,str) or not 1<=len(text)<=180
                        or not isinstance(expiry,str) or len(expiry)>45):continue
                payload={'text':text,'expires_utc':expiry}
            elif j['kind'] in ('help_control','monitor_control'):
                # A pure settings change (Help All on/off) requested from Discord or,
                # when an officer has armed it there, from WoS chat. No tablet movement.
                enabled=j.get('enabled')
                expiry=j.get('expires_utc')
                if type(enabled) is not bool or not isinstance(expiry,str) or len(expiry)>45:continue
                payload={'enabled':enabled,'expires_utc':expiry}
            with self.lock:
                self.db.execute('INSERT OR IGNORE INTO inbound '
                                '(id,kind,status,created_utc,payload) VALUES (?,?,?,?,?)',
                                (j['id'],j['kind'],'queued',now_utc(),json.dumps(payload)))
                self.db.commit()

    def accept_wos_command(self,command, observed_utc: str, cooldown_seconds: int=600) -> bool:
        """Deduplicate repeated screenshots and persist safe read-only requests.

        Status/info commands are recorded for later response integration. Explicit
        refresh verbs enqueue a normal Pi job. No game messages are posted.
        """
        from wos_commands import WoSCommand, COMMANDS
        if not isinstance(command,WoSCommand) or command.verb not in COMMANDS:return False
        try:
            stamp=datetime.fromisoformat(observed_utc.replace('Z','+00:00'))
            if stamp.tzinfo is None:return False
        except (TypeError,ValueError,AttributeError):return False
        with self.lock:
            row=self.db.execute('SELECT seen_utc FROM wos_commands WHERE verb=?',(command.verb,)).fetchone()
            if row:
                try:
                    prior=datetime.fromisoformat(row[0])
                    if (stamp-prior).total_seconds()<cooldown_seconds:return False
                except ValueError:pass
            self.db.execute('INSERT OR REPLACE INTO wos_commands VALUES (?,?)',(command.verb,stamp.isoformat()))
            if command.job:
                # One queued/running job of a type at a time; requests from
                # Discord and WoS share the same single tablet/navigation worker.
                busy=self.db.execute("SELECT 1 FROM inbound WHERE kind=? AND status IN ('queued','running') LIMIT 1",(command.job,)).fetchone()
                if not busy:
                    ident='wos_'+hashlib.sha256((command.verb+'|'+stamp.isoformat()).encode()).hexdigest()[:32]
                    self.db.execute('INSERT OR IGNORE INTO inbound (id,kind,status,created_utc) VALUES (?,?,?,?)',
                                    (ident,command.job,'queued',stamp.isoformat()))
            self.db.commit()
        return True

    def next_job(self):
        """Legacy (id, kind) shape remains compatible with older callers."""
        with self.lock:
            return self.db.execute("SELECT id,kind FROM inbound WHERE status='queued' AND kind!='monitor_control' ORDER BY CASE kind WHEN 'chat_send' THEN 0 WHEN 'help_control' THEN 1 ELSE 2 END, created_utc LIMIT 1").fetchone()
    def next_monitor_job(self):
        """Oldest queued Monitor on/off request; these run even while the Monitor is off."""
        with self.lock:
            return self.db.execute("SELECT id FROM inbound WHERE status='queued' AND kind='monitor_control' ORDER BY created_utc LIMIT 1").fetchone()

    def job_state(self, ident):
        """Return the persisted status of an inbound job, or None if absent.

        The dashboard uses this to preserve a non-replayable chat send marked
        uncertain instead of accidentally overwriting it with failed.
        """
        with self.lock:
            row = self.db.execute(
                'SELECT status FROM inbound WHERE id=?', (ident,)
            ).fetchone()
        return row[0] if row else None

    def job_payload(self, ident):
        with self.lock:
            row=self.db.execute('SELECT payload FROM inbound WHERE id=?',(ident,)).fetchone()
        if not row:return {}
        try:obj=json.loads(row[0])
        except (TypeError,ValueError):return {}
        return obj if isinstance(obj,dict) else {}

    def processing_jobs(self):
        with self.lock:
            return list(self.db.execute(
                "SELECT id,kind,created_utc FROM inbound WHERE status='processing' ORDER BY created_utc"))

    def recent_jobs(self, limit=15):
        """Newest inbound jobs for the dashboard's activity list."""
        with self.lock:
            rows=self.db.execute('SELECT id,kind,status,created_utc FROM inbound ORDER BY created_utc DESC LIMIT ?',
                                 (max(1,min(50,int(limit))),)).fetchall()
        return [{'id':r[0],'kind':r[1],'status':r[2],'created_utc':r[3]} for r in rows]
    def set_all_alerts(self, enabled, names):
        if type(enabled) is not bool:raise ValueError('Invalid alert setting')
        with self.lock:
            for name in names:
                if isinstance(name,str) and 0<len(name)<=110:
                    self.db.execute('INSERT OR REPLACE INTO alerts VALUES (?,?)',(name,int(enabled)))
            self.db.commit()
    def job_status(self,ident,status,detail=''):
        if status not in {'queued','running','processing','completed','failed','uncertain'}:
            raise ValueError('status')
        with self.lock:
            self.db.execute('UPDATE inbound SET status=? WHERE id=?',(status,ident))
            self.db.commit()
        if status in {'completed','failed','processing','uncertain'}:
            self.queue('status',{'job_id':ident,'status':status,'detail':str(detail)[:260]},
                       'receipt_'+ident+'_'+status)
    def close(self):
        with self.lock:self.db.close()

class HotBotLink:
    """Outbound-only; no incoming Pi port. Every request has a small bounded body."""
    def __init__(self,store:ControlStore,url:str,token:str):
        self.store=store;self.url=url.rstrip('/');self.token=token
        if self.url and not (self.url.startswith('https://') or self.url.startswith('http://127.0.0.1:')):
            raise ValueError('HotBot URL must use HTTPS')
    def request(self,method,path,payload=None,timeout=30):
        raw=json.dumps(payload).encode() if payload is not None else None
        req=Request(self.url+path,data=raw,method=method,
          headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
        with urlopen(req,timeout=timeout) as response:
            obj=json.loads(response.read(128000))
        if not isinstance(obj,dict):raise ValueError('Invalid HotBot response')
        return obj
    def run(self,stop:threading.Event):
        if not self.url or not self.token:return
        while not stop.is_set():
            try:
                self.once()
                # /ron/control is already long-polled (up to 20s) and wakes on
                # new jobs. Do not add an extra twelve-second blind delay.
                stop.wait(.75)
            except (HTTPError,URLError,OSError,ValueError) as exc:
                LOG.warning('HotBot offline; buffered changes retained: %s',exc)
                stop.wait(30)
            except Exception:
                LOG.exception('Unexpected HotBot sync failure')
                stop.wait(30)
    def once(self):
        self.store.seed_event_guides(8)
        batch=self.store.pending(10)
        self.store.due_reminders()
        if batch:
            reply=self.request('POST','/ron/sync',{'updates':batch},timeout=18)
            self.store.ack(reply.get('ack',[]))
        revision=int(self.store.setting('remote_revision',0))
        reply=self.request('GET',f'/ron/control?revision={revision}&wait=20',timeout=30)
        rule_changes=reply.get('rules')
        if isinstance(rule_changes,dict):
            self.store.put_setting('rules',rule_changes)
        settings=reply.get('schedules')
        if isinstance(settings,dict):
            self.store.put_setting('schedules',settings)
        shared_plans=reply.get('plans')
        if isinstance(shared_plans,dict):
            self.store.put_setting('plans',shared_plans)
        guilds=reply.get('guilds')
        if isinstance(guilds,dict):
            self.store.put_setting('plans_by_guild',{key:val['plans'] for key,val in guilds.items()
                if str(key).isdigit() and isinstance(val,dict) and isinstance(val.get('plans'),dict)})
        alerts=reply.get('alerts')
        if isinstance(alerts,dict):
            for name,enabled in alerts.items():
                if isinstance(name,str) and type(enabled) is bool:self.store.set_alert(name,enabled)
        # Rescue mode is decided in HotBot (!ron rescue on/off or the dashboard switch).
        if type(reply.get('rescue')) is bool:
            self.store.put_setting('rescue_enabled',reply['rescue'])
        self.store.incoming(reply.get('jobs',[]))
        if isinstance(reply.get('revision'),int):self.store.put_setting('remote_revision',reply['revision'])
        # Research NEW, unknown event names once through HotBot, not every scan.
        title=self.store.pending_research()
        if title:
            attempts=self.store.setting('research_attempts',{})
            last=float(attempts.get(title,0))
            if time.time()-last>=86400:
                attempts[title]=time.time()
                self.store.put_setting('research_attempts',attempts)
                try:
                    response=self.request('POST','/ron/research',{'title':title},timeout=45)
                    if response.get('result'):self.store.put_research(title,response['result'])
                except (HTTPError,URLError,OSError,ValueError) as exc:
                    LOG.warning('Event research unavailable for %s: %s',title,exc)
