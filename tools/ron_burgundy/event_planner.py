# tools/ron_burgundy/event_planner.py
from __future__ import annotations
__version__ = '1.2.1'
"""Event-specific reminders derived from calendar evidence + independently loaded rules.

A calendar window is NEVER an alliance battle time. Day-only calendars can
forecast an event; game-rule phase durations can predict registration and UTC
reset deadlines when their calendar anchor is trustworthy. Unknown event rules
produce no invented deadlines. Results must be deduped by a persistent store.
"""
import hashlib
from datetime import date, datetime, timedelta, timezone
from event_rules import match, extension

UTC = timezone.utc


def utc(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
        return result.astimezone(UTC) if result.tzinfo else None
    except ValueError:
        return None


def day(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def start_anchor(record):
    """Return (UTC start date, provenance) or (None,None).

    Calendar day columns are accepted only for previews/rule-derived deadlines
    when the name is recognised, the left edge is not clipped, and the frame
    contains a real start bar. This NEVER confers a confirmed battle *hour*.
    """
    verified = (record.get('time_evidence') == 'detail_popup'
                and record.get('status') == 'times_from_popup')
    if verified:
        d = utc(record.get('start_utc'))
        if d:
            return d.date(), 'popup'
    try:
        strength = float(record.get('recognition') or 0)
    except (ValueError, TypeError):
        strength = 0
    d = day(record.get('visible_start_date'))
    # Legacy calendar rows have no recognition/clipping fields. Do not trust them.
    if (d and strength >= .85 and record.get('bar_starts_here') is True
        and record.get('bar_clipped_left') is False):
        return d, 'calendar'
    return None, None


def _key(name, event_day, purpose):
    raw = '|'.join((name.casefold(), event_day.isoformat(), purpose))
    return 'eventplan_' + hashlib.sha256(raw.encode()).hexdigest()[:32]



def stable_jitter_seconds(event: str, day_key: str, purpose: str, spread: int=120) -> int:
    """Repeatable +/- jitter, so restarts do not reschedule notices unpredictably."""
    seed = f'{event}|{day_key}|{purpose}'.encode('utf-8')
    return int(hashlib.sha256(seed).hexdigest()[:8],16) % (2*spread + 1) - spread


def lead_due(deadline: datetime, name: str, date_key: str, purpose: str,
             minutes: int=15) -> datetime:
    return (deadline - timedelta(minutes=minutes) +
            timedelta(seconds=stable_jitter_seconds(name,date_key,purpose)))


def daily_reset_notices(*, now=None, enabled=None) -> list[dict]:
    """A gentle check-in before reset; never claim an account's Arena was unplayed."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC)
    reminders = {'arena': 'Check remaining Arena attempts before daily reset.',
                 'stamina': 'Check any uncollected daily Stamina and Intel rewards before reset.'}
    enabled = enabled if isinstance(enabled, dict) else {}
    result=[]
    for typ, wording in reminders.items():
        if enabled.get(typ, True) is False:continue
        purpose=f'daily_{typ}'
        due=lead_due(midnight,typ,now.date().isoformat(),purpose)
        notice=_notice(typ.title(),now.date(),purpose,wording,now=now,due=due,
                       expire=midnight, deadline=midnight,source='daily routine')
        if notice:result.append(notice)
    return result


def battle_slot_notices(record:dict, *, now=None) -> list[dict]:
    """Last-call for a distinct game-confirmed battle slot per legion."""
    now=(now or datetime.now(UTC)).astimezone(UTC)
    if not isinstance(record,dict) or record.get('source') != 'task_list_utc':return []
    title,rule=match(record.get('title',''))
    if title not in ('Foundry Battle','Canyon Clash','Tundra Arms League',
                     'Frostdragon Tyrant','Fortress Battles','Sunfire Castle'):
        return []
    start=utc(record.get('start_utc'))
    if start is None:return []
    side=record.get('legion',0)
    if type(side) is not int or side not in (0,1,2):return []
    if title in ('Foundry Battle','Canyon Clash','Tundra Arms League') and side==0:
        return []
    purpose=f'battle_last_call_legion_{side}'
    due=lead_due(start,title,str(side)+start.date().isoformat(),purpose)
    if now < due or now >= start:return []
    label=f'Legion {side}' if side else 'Battle'
    text=(f'LAST CALL: **{title} — {label}** starts at '
          f'{start.strftime("%H:%M UTC")} (confirmed from Task List). '
          'Check your assignment and prepare your troops.')
    note=_notice(title,start.date(),purpose,text,now=now,due=due,expire=start,
                 deadline=start,source='task_list_utc')
    if not note:return []
    note['id']+='_'+hashlib.sha256(start.isoformat().encode()).hexdigest()[:10]
    return [note]


def alliance_plan_notices(plans: dict, *, now=None) -> list[dict]:
    """Preloaded alliance-specific BiA/SvS instructions; day 0 is a general plan.

    Requires a manually entered start date or an independently verified schedule.
    Untrusted OCR proposals never arrive here without officer approval.
    """
    now=(now or datetime.now(UTC)).astimezone(UTC)
    if not isinstance(plans, dict):return []
    out=[]
    for code, name, length in (('bia','Brothers in Arms',2),('svs','SvS Preparation',5)):
        plan=plans.get(code,{})
        if not isinstance(plan,dict):continue
        start=day(plan.get('start_date'))
        if start is None:continue
        index=(now.date()-start).days+1
        if not 1 <= index <= length:continue
        instructions=plan.get('days',{}).get(str(index)) if isinstance(plan.get('days'),dict) else None
        if not isinstance(instructions,str) or not instructions.strip():continue
        due=datetime.combine(now.date(),datetime.min.time(),UTC) + timedelta(seconds=(120+stable_jitter_seconds(code,start.isoformat(),f'day{index}',100)))
        # A preloaded plan should also deliver if uploaded later the same day,
        # but not replay yesterday's plan after midnight.
        deadline=due+timedelta(days=1)
        note=_notice(name,start,f'alliance_plan_day{index}',
            f'**{name} day {index} — alliance instructions**: {instructions.strip()[:950]}',
            now=now,due=due,expire=deadline,source='approved alliance plan')
        if note:
            # ID must change if officer corrects the plan during the day.
            digest=hashlib.sha256(instructions.encode()).hexdigest()[:12]
            note['id']+='_'+digest
            out.append(note)
    return out

def _notice(name, event_day, purpose, text, *, now, due=None, expire=None, source='', deadline=None):
    """A planned notification; due-now filtering performed by the caller."""
    instant = due or now
    if instant > now or expire is not None and now >= expire:
        return None
    # Never flood Discord with a deadline missed during a prolonged outage.
    if due is not None and now-due > timedelta(minutes=58):
        return None
    data = {'title': name, 'summary': text, 'action_required': True,
            'notice_type': 'urgent_text', 'rule_source': source,
            'event_date': event_day.isoformat(), 'purpose': purpose, 'event_rule': True}
    if deadline:
        data['deadline_utc'] = deadline.isoformat()
    return {'id': _key(name, event_day, purpose), 'kind': 'notification', 'data': data}


def plan(record, *, now=None):
    """Return actionable ready notices for the current time, no external effects.

    Can calculate ordinary event final-reset reminders from the Calendar without
    trusting the Task List. Exact legion battle time is never inferred.
    """
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError('now must be UTC-aware')
    now = now.astimezone(UTC)
    title, rule = match(record.get('title', ''))
    if not rule or rule.get('kind') == 'unknown':
        return []
    seen = utc(record.get('observed_utc'))
    if seen is None or seen > now+timedelta(minutes=5) or now-seen > timedelta(days=18):
        return []
    event_day, evidence = start_anchor(record)
    if event_day is None:
        return []
    # A popup showing a week-long calendar banner for an event known to last
    # two/five days is NOT sufficient evidence of that event's actual start.
    # This specifically prevents the old "Brothers in Arms started Monday"
    # error when the entire calendar cycle is a week.
    published_days = rule.get('days')
    if type(published_days) is int and record.get('time_evidence') == 'detail_popup':
        recorded_start = utc(record.get('start_utc'))
        recorded_end = utc(record.get('end_utc'))
        if recorded_start and recorded_end:
            displayed = (recorded_end-recorded_start).total_seconds()/86400
            if not published_days-.5 <= displayed <= published_days+1.0:
                return []
    notices = []
    start = datetime.combine(event_day, datetime.min.time(), UTC)
    first_day = (event_day - now.date()).days
    # Notify only once about an upcoming named event. A first-day historical
    # row is not a fresh announcement. The calendar is an estimate, not a
    # confirmed battle start.
    if (rule.get('advance_notice', False) and 0 < first_day <= int(rule.get('lead_days', 14))
            and not (first_day == 1 and rule.get('replace_advance_on_prep_day'))):
        days = 'tomorrow' if first_day == 1 else f'in {first_day} days'
        action = rule.get('action', 'Check the event in game.')
        qualifier = 'Calendar forecast' if evidence == 'calendar' else 'Event details'
        # No exact in-game hour derived from the multi-day event window.
        msg = f'{qualifier}: **{title}** appears {days} (from {event_day.isoformat()} UTC). {action}'
        if rule.get('battle_minutes'):
            msg += ' The calendar is NOT the battle-time slot; confirm the alliance-selected time.'
        n = _notice(title, event_day, 'first_calendar_appearance', msg,
                    now=now, source=rule.get('source',''))
        if n: notices.append(n)

    # State castle battle can be worth a same-day heads-up. The date is
    # derived from calendar evidence, never a made-up clash start hour.
    if rule.get('same_day_notice') and first_day == 0:
        msg = ('TODAY: **'+title+'** appears in the event calendar. '
               +rule.get('action','Check the live countdown.')
               +' Confirm the live game countdown; calendar hours are not battle slots.')
        n = _notice(title,event_day,'battle_day_headsup',msg,now=now,
                    source=rule.get('source',''))
        if n: notices.append(n)

    phase = rule.get('phase_model')
    if isinstance(phase,dict) and phase.get('requires_calendar_anchor'):
        # Only infer a registration deadline when the anchor really matches
        # the official cycle weekday, never from an arbitrary Monday bar.
        if event_day.weekday() == phase.get('anchor_weekday'):
            offset = phase.get('registration_deadline_day')
            if type(offset) is int and 1 <= offset <= 10:
                closes = start + timedelta(days=offset)
                due = closes - timedelta(hours=1)
                msg = (f'LAST CALL: **{title} registration closes at the approaching UTC reset. '
                       f'{rule.get("action", "Finalise your registrations.")}')
                if phase.get('legions') == 2:
                    msg += ' Two legions may have different battle times; confirm both in-game.'
                n = _notice(title,event_day,'registration_last_call',msg,now=now,
                            due=due,expire=closes,deadline=closes,source=rule.get('source',''))
                if n: notices.append(n)

    if rule.get('final_reset_warning'):
        verified_end = utc(record.get('end_utc')) if record.get('duration_source') != 'rule' else None
        if verified_end and record.get('time_evidence') == 'detail_popup':
            closes = verified_end
        else:
            fixed_days = rule.get('days')
            # Fixed event durations can be counted from a recognised
            # calendar day; unknown-length events cannot.
            closes = (start+timedelta(days=fixed_days) if type(fixed_days) is int
                      and 1 <= fixed_days <= 30 else None)
        if closes:
            due = lead_due(closes,title,event_day.isoformat(),'final_reset_last_call')
            text = (f'LAST CALL: **{title}** closes at '
                    f'{closes.strftime("%H:%M UTC")}. {rule.get("action", "Claim rewards.")}')
            carry = rule.get('carryover')
            if carry:
                text += ' Note: ' + carry + '; this is not a currency-expiry warning.'
            n = _notice(title,event_day,'final_reset_last_call',text,now=now,
                        due=due,expire=closes,deadline=closes,source=rule.get('source',''))
            if n: notices.append(n)
    # An event with genuinely unusual mechanics may supply its own pure
    # build_notices(record, now) routine. Newly installed plugins work without
    # modifying this engine. Validate the shape before accepting a notice.
    custom = extension(title)
    if custom:
        try:
            extra = custom(dict(record), now)
            for item in extra if isinstance(extra, (list, tuple)) else ():
                if (isinstance(item, dict) and item.get('kind') == 'notification'
                    and isinstance(item.get('id'), str)
                    and isinstance(item.get('data'), dict)
                    and item['data'].get('action_required') is True):
                    notices.append(item)
        except Exception:
            import logging
            logging.getLogger('ron.event_planner').exception('Event plugin failed for %s', title)
    return notices
