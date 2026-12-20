# tools/ron_burgundy/modules/chat.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('chat', 'Alliance Chat', 'chat', 'continuous', implemented=True, needs_game_validation=False)


def capture(session):
    """Chat polling is handled by the shared Agent, not the route survey."""
    return None
