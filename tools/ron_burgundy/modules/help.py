# tools/ron_burgundy/modules/help.py
from __future__ import annotations

__version__ = "1.1.0"

from features import Feature

FEATURE = Feature('help', 'Alliance Help (healer)', 'help', 'periodic', implemented=True, needs_game_validation=True)


def capture(session):
    """Record a World Map screenshot; pressing Help is Agent-only and calibrated."""
    return session.capture("help_world", expects=("world",))
