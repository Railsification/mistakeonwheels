# tools/ron_burgundy/events/tundra_arms_league.py
from __future__ import annotations
__version__ = '1.1.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Tundra Arms League',
 'aliases': [],
 'category': 'alliance',
 'kind': 'alliance',
 'action': 'Check the voting, sign-up and battle phases. Register your legion before the closing reset.',
 'summary': 'Whiteout Survival Tundra Arms League event.',
 'source': 'https://centurygames.helpshift.com/hc/en/64-whiteout-survival/faq/8409-how-is-tundra-arms-league-held/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None,
 'phase_model': {'anchor_weekday': 0, 'voting_days': 2,
                 'registration_days': 3, 'registration_deadline_day': 5,
                 'matchmaking_days': 1, 'legions': 2,
                 'requires_calendar_anchor': True},
 'battle_slot_source': 'task_list',
 'phase_note': 'Monday-Tuesday voting; Wednesday-Friday sign-up; Saturday matchmaking; elimination rounds from Sunday. Battle slots depend on qualification.'}
