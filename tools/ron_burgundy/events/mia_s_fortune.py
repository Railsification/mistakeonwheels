# tools/ron_burgundy/events/mia_s_fortune.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': "Mia's Fortune",
 'aliases': ['Mia Fortune', 'Mia Fortune Hut', "Mia's Fortune"],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Collect tokens and complete reward boards; verify token carryover before spending.',
 'summary': 'Whiteout Survival Mia’s Fortune event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
