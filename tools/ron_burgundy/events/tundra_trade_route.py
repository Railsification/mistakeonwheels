# tools/ron_burgundy/events/tundra_trade_route.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Tundra Trade Route',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Check convoy dispatches and raid attempts; use the event window to claim any available '
           'rewards.',
 'summary': 'Convoy event, not the Trading Station exchange shop.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
