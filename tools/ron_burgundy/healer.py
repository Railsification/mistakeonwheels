# tools/ron_burgundy/healer.py
from __future__ import annotations

__version__ = "1.2.1"

"""Fast, conservatively scoped visual recognition for WoS Alliance Help.

Only the blue Alliance Help panel's distinctive green Help All button is
considered actionable.  No OCR, speculative coordinates, or global green-pixel
taps.  The World Map icon must be calibrated separately before navigation.
"""

from PIL import Image


def _pixel(image: Image.Image, x: float, y: float):
    return image.getpixel((min(image.width - 1, round(x * (image.width - 1))),
                           min(image.height - 1, round(y * (image.height - 1)))))[:3]


def help_panel_visible(image: Image.Image) -> bool:
    """Recognise the distinctive plain deep-blue body of the Help panel."""
    if not isinstance(image, Image.Image) or min(image.size) < 500:
        return False
    w, h = image.size
    if not .43 <= w / h <= .76:
        return False
    blue = 0
    for x, y in ((.1, .53), (.86, .53), (.1, .68), (.86, .68),
                 (.1, .78), (.88, .78)):
        r, g, b = _pixel(image, x, y)
        if r < 45 and 24 <= g <= 100 and 63 <= b <= 160 and b > g + 20:
            blue += 1
    # Also require the Help page's distinctive yellow Auto-Help card near
    # the top. A blue menu with a green purchase/claim button is NOT enough.
    yellow = 0
    for y in (.16, .19, .22, .25):
        for x in (.08, .12, .20, .47, .57):
            r, g, b = _pixel(image, x, y)
            if r >= 205 and g >= 150 and b <= 200 and r > b + 35:
                yellow += 1
    return blue >= 5 and yellow >= 4


def help_all_target(image: Image.Image) -> list[int] | None:
    """Return an interior Help All coordinate only when its green bar is visible.

    Adapts to both the 1200x1920 tablet and narrower portrait layouts. Scan
    the lower screen only after verifying the distinctive Help background.
    Never target rewards, chat controls, or an arbitrary green progress bar.
    """
    if not help_panel_visible(image):
        return None
    best = []
    for yy in range(860, 985, 5):
        y = yy / 1000
        matched = 0
        for xx in (30, 34, 38, 42, 46, 50, 54, 58, 62, 66, 70):
            r, g, b = _pixel(image, xx / 100, y)
            if 125 <= g <= 240 and r < 125 and b < 160 and g > r * 1.40 and g > b * 1.25:
                matched += 1
        if matched >= 7:
            best.append(y)
    # Two neighbouring rows with a wide green horizontal bar, not one badge.
    if len(best) < 2 or best[-1] - best[0] < .005:
        return None
    mid = best[len(best) // 2]
    # X=.59 avoids the white "Help All" label, but stays within the button.
    return [round(image.width * .59), round(image.height * mid)]


def help_icon_error(image: Image.Image, help_cfg: dict):
    """Mean grey difference (0..1) between the taught Help icon and the same spot now.

    None when no icon has been taught or the screen is not the World Map.
    Lower is a better match; the icon counts as present at or below max_error.
    """
    from pathlib import Path
    from PIL import ImageChops, ImageOps, ImageStat
    region = help_cfg.get("region")
    template = help_cfg.get("template")
    if (not isinstance(region, list) or len(region) != 4 or
            not isinstance(template, str) or not Path(template).is_file()):
        return None
    x, y, w, h = region
    if min(x, y) < 0 or w <= 0 or h <= 0 or x + w > image.width or y + h > image.height:
        return None
    with Image.open(template) as saved:
        sample = ImageOps.grayscale(saved).resize((64, 64))
    crop = ImageOps.grayscale(image.crop((x, y, x + w, y + h))).resize((64, 64))
    return ImageStat.Stat(ImageChops.difference(crop, sample)).mean[0] / 255.0


def green_ring_center(image: Image.Image, help_cfg: dict):
    """Find the Help bubble's green handshake ring near the taught spot.

    The icon shakes and its badge number changes, so a picture match is fragile.
    The dark-green ring is always there: look for it in the taught box (grown by
    40 %) and return the ring's centre, or None. Needs a ring-shaped spread of
    green pixels, not one green dot.
    """
    region = help_cfg.get("region")
    if not isinstance(region, list) or len(region) != 4:
        return None
    x, y, w, h = [int(v) for v in region]
    if w <= 0 or h <= 0:
        return None
    gx, gy = int(w * .4), int(h * .4)
    left, top = max(0, x - gx), max(0, y - gy)
    right, bottom = min(image.width, x + w + gx), min(image.height, y + h + gy)
    if right - left < 8 or bottom - top < 8:
        return None
    crop = image.convert("RGB").crop((left, top, right, bottom))
    cw, ch = crop.size
    step = max(1, min(cw, ch) // 60)
    px = crop.load()
    xs, ys, total = [], [], 0
    for yy in range(0, ch, step):
        for xx in range(0, cw, step):
            r, g, b = px[xx, yy][:3]
            total += 1
            if g >= 70 and g >= r + 28 and g >= b + 22 and g <= 190:
                xs.append(xx)
                ys.append(yy)
    if total == 0 or len(xs) / total < .025:
        return None
    if (max(xs) - min(xs)) < cw * .30 or (max(ys) - min(ys)) < ch * .30:
        return None
    return [left + (min(xs) + max(xs)) // 2, top + (min(ys) + max(ys)) // 2]


def active_world_icon(image: Image.Image, help_cfg: dict) -> bool:
    """Help icon showing on the World Map.

    World Map recognised: the green ring OR the saved picture is enough.
    Screen NOT recognised (the Help bubble and chat strip can confuse the
    recogniser): act only when the green ring AND the saved picture BOTH match at
    the taught spot, which is strong proof. Any other known screen: never.
    """
    from pathlib import Path
    from pi_agent import template_present
    from screen_state import recognize_fast

    state = recognize_fast(image)
    if state not in ("world", None):
        return False
    region = help_cfg.get("region")
    if not isinstance(region, list) or len(region) != 4:
        return False
    ring = bool(green_ring_center(image, help_cfg))
    if state == "world" and ring:
        return True
    template = help_cfg.get("template")
    picture = False
    if isinstance(template, str) and Path(template).is_file():
        with Image.open(template) as saved:
            picture = bool(template_present(image, region, saved,
                                            float(help_cfg.get("max_error", .12))))
    return picture if state == "world" else (ring and picture)
