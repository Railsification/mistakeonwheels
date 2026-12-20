# tools/ron_burgundy/events/alliance_mobilization.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Alliance Mobilization',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'Complete and claim alliance missions before reset; coordinate high-value mission refreshes.',
 'summary': 'Whiteout Survival Alliance Mobilization event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
