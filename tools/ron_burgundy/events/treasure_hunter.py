# tools/ron_burgundy/events/treasure_hunter.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Treasure Hunter',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Finish desired ice floors, collect the daily Treasure Warrant pickaxes and claim available '
           'rewards.',
 'summary': 'Five-day event. Daily missions award pickaxes; pickaxes may carry over, so do not tell '
            'members they expire.',
 'source': 'https://www.whiteoutsurvival.wiki/events/treasure-hunter/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': 'pickaxes carry over',
 'days': 5,
 'battle_minutes': None}
