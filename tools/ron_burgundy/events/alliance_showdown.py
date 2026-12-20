# tools/ron_burgundy/events/alliance_showdown.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Alliance Showdown',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'Complete the current day’s point objectives before UTC reset; save resources for high-value '
           'stages.',
 'summary': 'Whiteout Survival Alliance Showdown event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
