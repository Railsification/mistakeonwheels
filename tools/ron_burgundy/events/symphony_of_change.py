# tools/ron_burgundy/events/symphony_of_change.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Symphony of Change',
 'aliases': ['Symphony Of Change', 'Symphony of Changes'],
 'category': 'event',
 'kind': 'event',
 'action': 'Check unlock/preparation milestones; avoid wasting upgrade materials.',
 'summary': 'Whiteout Survival Symphony of Change event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
