# tools/ron_burgundy/events/bear_hunt.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Bear Hunt',
 'aliases': ['Bear Trap', 'Hunting Trap'],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'Check the alliance-selected Bear Hunt start, prepare rally heroes and free marching queues.',
 'summary': 'Whiteout Survival Bear Hunt event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': 30}
