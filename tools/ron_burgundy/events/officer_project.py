# tools/ron_burgundy/events/officer_project.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Officer Project',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Train/promote troops and spend items only on the current scoring objectives.',
 'summary': 'Whiteout Survival Officer Project event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 2,
 'battle_minutes': None}
