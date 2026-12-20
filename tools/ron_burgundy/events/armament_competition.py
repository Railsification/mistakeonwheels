# tools/ron_burgundy/events/armament_competition.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Armament Competition',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Spend gear materials toward reachable milestone rewards before event reset.',
 'summary': 'Whiteout Survival Armament Competition event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 2,
 'battle_minutes': None}
