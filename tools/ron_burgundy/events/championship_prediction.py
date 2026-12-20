# tools/ron_burgundy/events/championship_prediction.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Championship Prediction',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Submit eligible predictions before the prediction window closes.',
 'summary': 'Whiteout Survival Championship Prediction event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
