# tools/ron_burgundy/events/working_overtime.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Working Overtime',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Finish available missions and claim remaining milestone rewards.',
 'summary': 'Whiteout Survival Working Overtime event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
