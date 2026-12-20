# tools/ron_burgundy/events/winter_siege.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Winter Siege',
 'aliases': [],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Check the battle period and alliance instructions before joining.',
 'summary': 'Whiteout Survival Winter Siege event.',
 'source': 'https://www.whiteoutsurvival-community.com/tools/wiki/events.html',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
