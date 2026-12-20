# tools/ron_burgundy/events/state_transfer.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'State Transfer',
 'aliases': ['State Transfer Event'],
 'category': 'event',
 'kind': 'event',
 'action': 'Check invitation and transfer requirements; use official transfer dates.',
 'summary': 'Whiteout Survival State Transfer event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
