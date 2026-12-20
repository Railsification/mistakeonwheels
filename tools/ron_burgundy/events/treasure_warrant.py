# tools/ron_burgundy/events/treasure_warrant.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Treasure Warrant',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Collect daily pickaxes: Polar Terror rally, alliance contributions and troop training '
           'objectives.',
 'summary': 'Daily missions within Treasure Hunter; not a separate five-day event. Tie reminders to '
            'Treasure Hunter dates.',
 'source': 'https://www.whiteoutsurvival.wiki/events/treasure-hunter/',
 'advance_notice': False,
 'default_alert': False,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': 'pickaxes carry over',
 'days': None,
 'battle_minutes': None}
