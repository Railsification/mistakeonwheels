# tools/ron_burgundy/events/treasure_search.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Treasure Search',
 'aliases': ['Treasure Search Rewards'],
 'category': 'event',
 'kind': 'event',
 'action': 'Use available searches within the Treasure Hunter window; pickaxes carry over.',
 'summary': 'Whiteout Survival Treasure Search event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/treasure-hunter/',
 'advance_notice': False,
 'default_alert': False,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': 'pickaxes carry over',
 'days': None,
 'battle_minutes': None}
