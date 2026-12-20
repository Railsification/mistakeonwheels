# tools/ron_burgundy/events/tundra_trading_station.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Tundra Trading Station',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Prepare surplus shards and widgets to trade for vouchers; compare shop offers before '
           'spending.',
 'summary': 'Two-day exchange window. Trade Vouchers carry over and do not expire.',
 'source': 'https://centurygames.helpshift.com/hc/en/64-whiteout-survival/section/1271-tundra-trading-station/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': 'Trade Vouchers never expire',
 'days': 2,
 'battle_minutes': None}
