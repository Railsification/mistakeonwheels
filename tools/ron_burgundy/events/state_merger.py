# tools/ron_burgundy/events/state_merger.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'State Merger',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Read official state-merger notices and deadlines; no inferred dates.',
 'summary': 'Whiteout Survival State Merger event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': False,
 'default_alert': False,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
