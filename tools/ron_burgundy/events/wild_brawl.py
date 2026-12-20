# tools/ron_burgundy/events/wild_brawl.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Wild Brawl',
 'aliases': [],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Enter available matchmaking windows and use remaining daily matches.',
 'summary': 'Whiteout Survival Wild Brawl event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/wild-brawl/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 2,
 'battle_minutes': None}
