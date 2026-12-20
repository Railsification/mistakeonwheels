# tools/ron_burgundy/events/state_of_power.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'State of Power',
 'aliases': ['SVS', 'State vs State', 'KvK', 'SVS – State Of Power'],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Check the current SvS stage and Castle Battle start; save materials for preparation '
           'scoring.',
 'summary': 'Whiteout Survival State of Power event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
