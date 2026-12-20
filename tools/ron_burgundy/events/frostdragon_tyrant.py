# tools/ron_burgundy/events/frostdragon_tyrant.py
from __future__ import annotations
__version__ = '1.2.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Frostdragon Tyrant',
 'aliases': ['Frostdragon'],
 'category': 'combat',
 'kind': 'alliance',
 'action': 'Confirm your state and legion sign-up, qualified roster and battle time.',
 'summary': 'Whiteout Survival Frostdragon Tyrant event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None,
 'phase_model': {'anchor_weekday': 0, 'registration_deadline_day': 2,
                 'requires_calendar_anchor': True, 'legions': 0},
 'battle_slot_source': 'task_list',
 # Rearmament phase (55 h after the battle, per published phase lengths): the store/exchange
 # stays open while the calendar bar runs on. Change with `!ron remind storehours`.
 'shop_window_hours': 55,
 'phase_note': 'Monday-Tuesday sign-up, Wednesday-Thursday combatant dispatch, Friday-Sunday battle eve; Sunday 11:00 UTC entry, 12:00-18:00 UTC capital battle (check current in-game schedule).'}
