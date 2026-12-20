# tools/ron_burgundy/calendar_scan.py
from __future__ import annotations

__version__ = "1.0.0"

from PIL import Image, ImageChops, ImageStat


class CalendarCoverage:
    """Track page changes and detect the bottom. Never claim full coverage
    merely because the maximum number of pages was reached.
    """

    def __init__(self, *, max_pages: int = 16):
        self.max_pages = max_pages
        self.pages = 0
        self.repeats = 0
        self.end_verified = False
        self._last = None

    @staticmethod
    def thumbnail(image: Image.Image) -> Image.Image:
        w, h = image.size
        # No UTC clock and no top tab text: changes reflect actual calendar rows.
        return image.crop((int(w*.10), int(h*.25), int(w*.90), int(h*.87))).resize((96, 96)).convert("L")

    def observe(self, image: Image.Image) -> str:
        now = self.thumbnail(image)
        self.pages += 1
        if self._last is None:
            status = "start"
        else:
            difference = ImageStat.Stat(ImageChops.difference(now, self._last)).mean[0]
            # At the bottom, a further upward swipe does not change content.
            if difference < 2.5:
                self.repeats += 1
                status = "unchanged"
            else:
                self.repeats = 0
                status = "advance"
        self._last = now
        if self.repeats >= 2:
            self.end_verified = True
            return "end"
        return status

    @property
    def coverage_status(self) -> str:
        return "stationary_after_swipes_review" if self.end_verified else "not_verified"
