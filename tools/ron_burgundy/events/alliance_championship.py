# tools/ron_burgundy/events/alliance_championship.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Alliance Championship',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'Register troops/formation before the deadline and confirm assigned lane.',
 'summary': 'Whiteout Survival Alliance Championship event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
