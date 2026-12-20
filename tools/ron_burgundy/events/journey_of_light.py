# tools/ron_burgundy/events/journey_of_light.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Journey of Light',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Complete outstanding flights and claim journey milestones; unopened flight chests auto-open, and Pocket Watches carry over.',
 'summary': 'Whiteout Survival Journey of Light event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/journey-of-light/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': 'Pocket Watches stay in the backpack; unopened flight chests auto-open at event end',
 'days': 5,
 'battle_minutes': None}
