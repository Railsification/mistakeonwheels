# tools/ron_burgundy/events/brothers_in_arms.py
from __future__ import annotations
__version__ = '1.1.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Brothers in Arms',
 'aliases': ['Brother in Arms', 'Brother In Arms (Kill Event)', 'BiA'],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Kill event active: shield or coordinate sanctioned PvP; check alliance instructions before '
           'attacking.',
 'summary': 'Whiteout Survival Brothers in Arms event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 2,
 'battle_minutes': None,
 'alliance_plan_override': True,
 'plan_source': 'Approved Discord / DM instructions from alliance leadership override generic tips.'}
