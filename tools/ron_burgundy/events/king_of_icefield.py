# tools/ron_burgundy/events/king_of_icefield.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'King of Icefield',
 'aliases': ['King of the Icefield', 'KOI'],
 'category': 'event',
 'kind': 'event',
 'action': 'Check the current day’s scoring categories; claim milestone chests before reset.',
 'summary': 'Whiteout Survival King of Icefield event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 7,
 'battle_minutes': None}
