# tools/ron_burgundy/events/exclusive_gear_forge.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Exclusive Gear Forge',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Review current gear rewards and decide whether to spend before event expiry.',
 'summary': 'Whiteout Survival Exclusive Gear Forge event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
