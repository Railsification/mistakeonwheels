# tools/ron_burgundy/events/power_up.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Power Up',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Check power-gain milestones before committing materials.',
 'summary': 'Whiteout Survival Power Up event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
