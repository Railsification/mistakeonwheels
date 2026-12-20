# tools/ron_burgundy/events/silver_shell_shop.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Silver Shell Shop',
 'aliases': ['Silver Shell Events'],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Spend only if the item is worthwhile; verify whether shells carry over.',
 'summary': 'Whiteout Survival Silver Shell Shop event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
