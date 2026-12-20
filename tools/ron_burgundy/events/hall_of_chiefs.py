# tools/ron_burgundy/events/hall_of_chiefs.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Hall of Chiefs',
 'aliases': ['Hall of Chief'],
 'category': 'event',
 'kind': 'event',
 'action': 'Plan the active day’s scoring stage; spend only for reachable milestones.',
 'summary': 'Early-state score event has different versions: six days in Gen 1 and seven in Gen 2, with rotating daily scoring objectives. Confirm the active state-specific schedule.',
 'source': 'https://www.whiteoutsurvival.wiki/events/hall-of-chief/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
