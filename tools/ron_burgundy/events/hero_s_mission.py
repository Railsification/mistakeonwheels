# tools/ron_burgundy/events/hero_s_mission.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': "Hero's Mission",
 'aliases': ["Hero's Mission"],
 'category': 'event',
 'kind': 'event',
 'action': 'Complete Reaper hunts and claim event rewards.',
 'summary': 'Whiteout Survival Hero’s Mission event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
