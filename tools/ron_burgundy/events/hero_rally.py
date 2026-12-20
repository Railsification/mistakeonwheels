# tools/ron_burgundy/events/hero_rally.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Hero Rally',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Check current available hero shards and claim time-limited event rewards.',
 'summary': 'Whiteout Survival Hero Rally event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
