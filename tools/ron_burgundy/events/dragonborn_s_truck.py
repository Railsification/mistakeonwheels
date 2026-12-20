# tools/ron_burgundy/events/dragonborn_s_truck.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': "Dragonborn's Truck",
 'aliases': ["Dragonborn's Truck"],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Claim available truck rewards and check whether event currency expires before the shop '
           'closes.',
 'summary': 'Whiteout Survival Dragonborn’s Truck event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'spend_currency': 'Scaled Crystals', 'reminder_hours_before_end': 1, 'default_reminder': True,
 'days': 7,
 'battle_minutes': None}
