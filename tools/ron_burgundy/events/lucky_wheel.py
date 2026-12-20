# tools/ron_burgundy/events/lucky_wheel.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Lucky Wheel',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Use saved gems during the wheel’s current window; verify spins and claim milestone rewards.',
 'summary': 'Whiteout Survival Lucky Wheel event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
