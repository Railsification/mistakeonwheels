# tools/ron_burgundy/events/wish_station.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Wish Station',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Check event draws and use currency before reset only if its expiry is confirmed.',
 'summary': 'Whiteout Survival Wish Station event.',
 'source': 'https://www.whiteoutsurvival-community.com/tools/wiki/events.html',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
