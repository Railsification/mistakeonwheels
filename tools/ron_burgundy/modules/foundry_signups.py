# tools/ron_burgundy/modules/foundry_signups.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('foundry_signups', 'Foundry registrations', 'foundry_signups', 'on_demand', implemented=False, needs_game_validation=True)


def capture(session):
    """This feature requires a real screen calibration before activation."""
    raise RuntimeError("Feature needs game screen validation")
