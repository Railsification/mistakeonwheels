# tools/ron_burgundy/events/defeat_nearby_beasts.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Defeat Nearby Beasts',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Complete beast and rally targets to claim the daily/event milestones.',
 'summary': 'Whiteout Survival Defeat Nearby Beasts event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 2,
 'battle_minutes': None}
