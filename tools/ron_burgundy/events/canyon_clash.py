# tools/ron_burgundy/events/canyon_clash.py
from __future__ import annotations
__version__ = '1.1.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Canyon Clash',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'R4/R5: confirm both legion registrations and battle slots before sign-ups close.',
 'summary': 'Saturday/Sunday voting, Monday/Tuesday registration, Wednesday matchmaking, Thursday '
            'battle. Two legions may use different battle slots.',
 'source': 'https://centurygames.helpshift.com/hc/en/64-whiteout-survival/faq/7874-what-is-canyon-clash/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': 60,
 'phase_model': {'anchor_weekday': 5,
                 'cycle_days': 6,
                 'voting_days': 2,
                 'registration_days': 2,
                 'matchmaking_days': 1,
                 'battle_minutes': 60,
                 'legions': 2,
                 'registration_deadline_day': 4,
                 'requires_calendar_anchor': True},
 'battle_slot_source': 'task_list'}
