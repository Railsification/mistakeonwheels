# tools/ron_burgundy/events/svs_preparation.py
from __future__ import annotations
__version__ = '1.1.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'SVS Preparation',
 'aliases': ['SvS Prep', 'SvS Prep · 5 Days', 'War Preparation'],
 'category': 'event',
 'kind': 'event',
 'action': 'Check the current five-day SvS scoring stage and finish milestones before daily reset.',
 'summary': 'Whiteout Survival SVS Preparation event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 5,
 'battle_minutes': None,
 'alliance_plan_override': True,
 'plan_source': 'Approved Discord / DM instructions from alliance leadership override generic tips.'}
