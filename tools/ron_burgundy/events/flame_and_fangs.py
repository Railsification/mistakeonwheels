# tools/ron_burgundy/events/flame_and_fangs.py
from __future__ import annotations
__version__ = '1.1.2'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Flame and Fangs',
 'aliases': ['Flame and Fang', 'Flame Fangs'],
 'category': 'event',
 'kind': 'event',
 'action': 'The day BEFORE the event (UTC): 00:00 — complete and COLLECT regular Intel, ignore Agnes. 08:00 — complete normal Intel AND Agnes Efficient Recon Intel; DO NOT COLLECT either. 16:00 — DO NOTHING. At the next 00:00 UTC when the event starts, claim saved Intel rewards. The event has two earning days and a final spend-only day for Crystallite Cores; unspent cores convert to Meat.',
 'summary': 'Three-day event: two days earning Crystallite Cores from qualifying Intel and Firebeasts, then one final redemption-only day. Unspent currency converts into meat.',
 'source': 'https://www.whiteoutsurvival.wiki/events/flame-and-fang/',
 'advance_notice': True,
 'replace_advance_on_prep_day': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 3,
 'battle_minutes': None}


def build_notices(record: dict, now) -> list[dict]:
    """Actionable 24h pre-event Lighthouse claim plan, from a trusted calendar start.

    Trigger after the preceding UTC reset, and catch up later that same day
    if the once-daily calendar scan discovered the event after midnight.
    """
    import hashlib
    from datetime import datetime, time, timedelta, timezone
    from event_planner import start_anchor

    if now.tzinfo is None:
        return []
    now = now.astimezone(timezone.utc)
    day, evidence = start_anchor(record)
    if day is None or (day - now.date()).days != 1:
        return []
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    due = start - timedelta(days=1)
    if now < due or now >= start:
        return []
    # A complete timetable is essential: early messages remain useful through
    # the whole preparatory day and late discoveries don't invent catch-up.
    hour = now.hour
    if hour < 8:
        next_step = 'NEXT at 08:00 UTC: complete regular AND Agnes Intel without collecting any rewards.'
    elif hour < 16:
        next_step = 'Once the 08:00 UTC normal and Agnes Intel are finished, DO NOTHING more today.'
    else:
        next_step = ('After 08:00 UTC there are NO further preparation actions. '
                     'Do not activate Agnes or complete/collect Intel now. Do not try to recreate missed batches.')
    summary = (
        '**Flame & Fangs — prepare the day BEFORE the event (UTC).** '
        '00:00 — Complete and COLLECT regular Intel; ignore Agnes. '
        '08:00 — Complete normal Intel AND Agnes Efficient Recon Intel; DO NOT COLLECT either set of rewards. '
        '16:00 — DO NOTHING. No more Intel or Agnes actions today. '
        'Next 00:00 UTC, when Flame & Fangs begins — collect the saved rewards. '
        + next_step
    )
    ident = 'eventplan_' + hashlib.sha256(
        ('Flame and Fangs|' + day.isoformat() + '|intel_prep_24h').encode()
    ).hexdigest()[:32]
    return [{'id': ident, 'kind': 'notification', 'data': {
        'title': 'Flame and Fangs', 'summary': summary,
        'action_required': True, 'notice_type': 'urgent_text',
        'event_rule': True, 'purpose': 'intel_prep_24h',
        'event_date': day.isoformat(), 'rule_source': EVENT['source'],
        'deadline_utc': start.isoformat(),
    }}]
