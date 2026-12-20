# tools/ron_burgundy/modules/notice.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('notice', 'Alliance Notices', 'notice', 'on_change', implemented=False, needs_game_validation=True)


def capture(session):
    """This feature requires a real screen calibration before activation."""
    raise RuntimeError("Feature needs game screen validation")
