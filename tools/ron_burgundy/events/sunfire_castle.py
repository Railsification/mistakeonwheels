# tools/ron_burgundy/events/sunfire_castle.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Sunfire Castle',
 'aliases': ['Castle Battle', 'Castle', 'Sunfire Castle Battle', 'Castle Siege'],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Prepare for today’s Castle Battle; confirm start time and formation with alliance '
           'leadership.',
 'summary': 'State castle control battle; the calendar may show an event window, not the actual battle '
            'start. Confirm on the state battle screen.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'same_day_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
