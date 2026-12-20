# tools/ron_burgundy/events/fortress_battles.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Fortress Battles',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'R4/R5: confirm fortress or stronghold registration and scheduled battle start; members '
           'check assignments.',
 'summary': 'Whiteout Survival Fortress Battles event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
