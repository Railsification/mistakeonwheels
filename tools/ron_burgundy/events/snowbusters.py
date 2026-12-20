# tools/ron_burgundy/events/snowbusters.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Snowbusters',
 'aliases': ['Snowbuster'],
 'category': 'event',
 'kind': 'event',
 'action': 'Use the daily event resources and clear remaining stages before the final reset.',
 'summary': 'Whiteout Survival Snowbusters event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
