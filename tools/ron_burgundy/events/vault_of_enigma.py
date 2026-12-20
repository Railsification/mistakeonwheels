# tools/ron_burgundy/events/vault_of_enigma.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Vault of Enigma',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Purchase the eligible daily chest to complete the five-day sequence; claim the final selectable reward.',
 'summary': 'Whiteout Survival Vault of Enigma event.',
 'source': 'https://www.whiteoutsurvival.wiki/events/vault-of-enigma/',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': 5,
 'battle_minutes': None}
