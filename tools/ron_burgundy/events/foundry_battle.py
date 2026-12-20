# tools/ron_burgundy/events/foundry_battle.py
from __future__ import annotations
__version__ = '1.1.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Foundry Battle',
 'aliases': ['Foundry'],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'R4/R5: finalise both legion rosters and time slots before registration closes. Members: '
           'confirm your assigned legion.',
 'summary': 'Two days voting, two days registration, two days matchmaking, then a 60-minute battle for '
            'each legion. Battle times are selected by alliance officers.',
 'source': 'https://centurygames.helpshift.com/hc/en/64-whiteout-survival/faq/6576-foundry-schedule/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 9,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': 60,
 'phase_model': {'anchor_weekday': 0,
                 'cycle_days': 7,
                 'voting_days': 2,
                 'registration_days': 2,
                 'matchmaking_days': 2,
                 'battle_minutes': 60,
                 'legions': 2,
                 'registration_deadline_day': 4,
                 'requires_calendar_anchor': True},
 'battle_slot_source': 'task_list'}
