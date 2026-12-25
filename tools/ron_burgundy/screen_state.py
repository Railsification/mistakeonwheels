# tools/ron_burgundy/screen_state.py
from __future__ import annotations

__version__ = "1.3.1"

import re
from typing import Optional

from PIL import Image, ImageStat


def _words(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).casefold()).strip()


def _sample(image: Image.Image, xfrac: float, yfrac: float) -> tuple[float, float, float]:
    """Mean RGB of a small area, independent of the screen's native resolution."""
    w, h = image.size
    x, y = round(w * xfrac), round(h * yfrac)
    radius = max(3, round(w / 300))
    rgb = image.convert("RGB")
    return tuple(ImageStat.Stat(rgb.crop((max(0, x-radius), max(0, y-radius),
                                          min(w, x+radius+1), min(h, y+radius+1)))).mean)


def _visual_chat_state(image: Optional[Image.Image]) -> str | None:
    """Detect chat tabs and input from the real 1200x1920 game UI.

    The active Chat tab is light blue, Alliance Notice inactive dark blue,
    with a pale input field below. The inverse tabs mark Alliance Notice.
    Require all distinctive UI regions; otherwise return unknown.
    """
    if image is None or not hasattr(image, "size"):
        return None
    w, h = image.size
    if w < 650 or h < 1000 or not 0.53 <= w / h <= 0.75:
        return None
    left = _sample(image, .16, .175)
    right = _sample(image, .80, .175)
    input_area = _sample(image, .22, .952)
    header = _sample(image, .28, .045)
    if not (header[0] < 90 and header[2] < 155):
        return None
    if (left[0] - right[0] >= 40 and left[1] - right[1] >= 45
            and left[2] - right[2] >= 45
            and input_area[0] > 155 and input_area[1] > 185 and input_area[2] > 195):
        return "chat"
    if (right[0] - left[0] >= 40 and right[1] - left[1] >= 45
            and right[2] - left[2] >= 45):
        return "alliance_notice"
    return None



def _visual_world_state(image: Optional[Image.Image]) -> bool:
    """Detect the stable world-map bottom navigation despite transient banners.

    The five-icon world-map navigation has a uniform blue footer at the very
    bottom. Other screens (including chat and mail) do not use this colour.
    Sample several points away from buttons. Never classify a landscape or
    unrecognised-size screenshot as a world map.
    """
    if image is None or not hasattr(image, "size"):
        return False
    w, h = image.size
    if w < 650 or h < 1000 or not .53 <= w / h <= .75:
        return False
    # Extracted from unscaled SM-X205 1200x1920 captures; tolerate UI gradients.
    for xfrac, yfrac in ((.33, .984), (.52, .984), (.63, .984), (.79, .984)):
        r, g, b = _sample(image, xfrac, yfrac)
        if not (68 <= r <= 112 and 103 <= g <= 151 and 151 <= b <= 205
                and b > g + 28 and g > r + 17):
            return False
    return True


def world_announcement_candidate(image: Optional[Image.Image]) -> bool:
    """Cheap visual prefilter for a *large* golden World Map announcement.

    A Sunfire Castle occupies much of the centre in a non-interactive gold/cream
    banner. Do not OCR every ordinary World Map frame: require both the real
    map footer and a sufficiently large coloured obstruction in its centre.
    This is only a candidate: OCR of the announcement title must confirm it
    before any navigation action is allowed.
    """
    if not _visual_world_state(image):
        return False
    w, h = image.size
    patch = image.convert('RGB').crop((round(w*.18), round(h*.28),
                                        round(w*.83), round(h*.84)))
    patch = patch.resize((45, 45))
    golden = cream = 0
    pixels = patch.load()
    for y in range(patch.height):
        for x in range(patch.width):
            r, g, b = pixels[x, y]
            if r >= 155 and g >= 95 and r > b * 1.35 and g > b * 1.15:
                golden += 1
            if r >= 185 and g >= 160 and 105 <= b <= 215 and r > b * 1.13:
                cream += 1
    count = patch.width * patch.height
    return golden >= count * .15 and cream >= count * .055


# Share of screen width / height, measured on real tablet screenshots (winter UI, Dec 2026).
WORLD_BUTTON_BOX = ((.835, .89), (.945, .965))    # City screen: the World button, bottom right
QUIT_CANCEL_BOX = ((.22, .40), (.607, .628))      # "Quit game?" box: the orange Cancel button


def _share(image, box, test) -> float:
    """Fraction of pixels inside a fractional box that pass a colour test."""
    w, h = image.size
    (x0, x1), (y0, y1) = box
    crop = image.convert("RGB").crop((int(w * x0), int(h * y0),
                                      max(int(w * x1), int(w * x0) + 1),
                                      max(int(h * y1), int(h * y0) + 1)))
    crop = crop.resize((max(1, crop.width // 4), max(1, crop.height // 4)))
    data = crop.load()
    hits = sum(1 for y in range(crop.height) for x in range(crop.width) if test(*data[x, y]))
    return hits / max(1, crop.width * crop.height)


def _dimmed(image) -> bool:
    """A modal box darkens the whole game behind it (about 60 against about 160)."""
    w, h = image.size
    top = image.convert("RGB").crop((0, 0, w, h * 35 // 100)).resize((60, 40))
    return sum(ImageStat.Stat(top).mean) / 3 < 100


def chat_screen_visual(image: Optional[Image.Image]) -> bool:
    """Alliance/World chat: dark navy title bar, bluish text box and grey Send at the bottom.

    Measured on real winter-UI chat screenshots, where the older tab-colour check
    fails and the chat even passed for Mail (so Ron backed out of chat).
    """
    if image is None or not hasattr(image, "size"):
        return False
    w, h = image.size
    if w < 300 or h < 500 or not .53 <= w / h <= .75:
        return False
    navy = _share(image, ((.3, .6), (.01, .05)), lambda r, g, b: r < 45 and g < 100 and b > 40 and b > r + 20)
    box = _share(image, ((.12, .50), (.945, .965)), lambda r, g, b: b > 140 and b >= r + 12 and r > 95)
    send = _share(image, ((.74, .86), (.945, .965)),
                  lambda r, g, b: abs(r - b) < 30 and abs(r - g) < 25 and 45 < r < 175)
    if not (navy > .6 and box > .5 and send > .5):
        return False
    # Only the Alliance tab (middle of World / Alliance / Personal) counts: the
    # selected tab is clearly brighter than the other two (even on a dimmed frame).
    def light(x):
        return sum(sum(_sample(image, x, y)) for y in (.07, .08)) / 6
    left, mid, right = light(.2), light(.5), light(.8)
    return mid > 1.25 * left and mid > 1.25 * right


def quit_dialog_visual(image: Optional[Image.Image]) -> bool:
    """The game's "Quit game?" box: dimmed game, orange Cancel left of blue Confirm."""
    if image is None or not hasattr(image, "size"):
        return False
    w, h = image.size
    if w < 300 or h < 500 or not .53 <= w / h <= .75 or not _dimmed(image):
        return False
    orange = _share(image, ((.18, .44), (.60, .635)),
                    lambda r, g, b: r > 200 and 70 < g < 150 and b < 80)
    blue = _share(image, ((.55, .80), (.60, .635)), lambda r, g, b: b > 190 and r < 150)
    return orange > .4 and blue > .4


def world_announcement_text(text: str) -> bool:
    """Require a specific non-interactive World Map popup title before Back.

    Normalise punctuation / whitespace commonly misread around the title.
    Generic rewards, confirmations and unverified screens are not dismissible
    solely because a gold region was observed.
    """
    words = _words(text)
    return bool(re.search(r'\bsunfire\s+castle\s+occupied\b', words))


def _selected_events_tab(image: Optional[Image.Image]) -> str | None:
    """Identify which Events tab is selected from the tab BACKGROUNDS.

    On the native 1200x1920 WoS UI, a selected event tab has a pale
    background while an inactive tab is deep blue. Sample blank portions
    away from icons/text. This helps when Tesseract misses small Calendar
    labels or the date grid. Do not use it on arbitrary screen content.
    """
    if image is None or not hasattr(image, "size"):
        return None
    w, h = image.size
    if w < 650 or h < 1000 or not .53 <= w / h <= .75:
        return None
    left = _sample(image, .13, .09)
    middle = _sample(image, .37, .09)

    def light(rgb):
        return min(rgb) > 185

    def blue(rgb):
        r, g, b = rgb
        return 30 <= r <= 100 and 65 <= g <= 145 and 110 <= b <= 210 and b > g + 15

    if light(left) and blue(middle):
        return "calendar"
    if blue(left) and light(middle):
        return "events"
    return None


def selected_mail_tab(image: Optional[Image.Image], text: str | None = None) -> str | None:
    """Identify selected Mail category by its pale tab background.

    Sample the blank region near the top of each tab, above the label text.
    Inactive tabs are blue. Never guess when more than one tab looks active.
    """
    if text is not None and "mail" not in _words(text).split():
        return None
    if image is None or not hasattr(image, "size"):
        return None
    w, h = image.size
    if w < 650 or h < 1000 or not .53 <= w / h <= .75:
        return None
    candidates = {
        "wars": .16, "alliance": .315, "system": .50,
        "reports": .67, "starred": .85,
    }
    selected = []
    for name, xf in candidates.items():
        r, g, b = _sample(image, xf, .073)
        if min(r, g, b) > 185 and max(r, g, b) - min(r, g, b) < 45:
            selected.append(name)
    return selected[0] if len(selected) == 1 else None


def _visual_mail_state(image: Optional[Image.Image]) -> bool:
    """Require five-tab Mail header colours and header band, not unreliable OCR.

    Tabs have four muted blue backgrounds and exactly one cream selected tab.
    Ordinary game/world screens lack this particular fixed set of pixels.
    """
    if selected_mail_tab(image) is None:
        return False
    for x in (.16, .315, .50, .67, .85):
        r, g, b = _sample(image, x, .035)
        if not (r < 35 and 26 < g < 95 and 55 < b < 140):
            return False
    return True


def task_red_dot_present(image: Optional[Image.Image], region: object) -> bool:
    """Detect a red badge ONLY inside the Task List's calibrated indicator ROI.

    The screen contains several unrelated red badges; never search globally.
    A 2-D cluster, not an isolated red pixel, is required.
    """
    if image is None or not isinstance(region, (list, tuple)) or len(region) != 4:
        return False
    if (any(not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in region)
            or region[2] <= 0 or region[3] <= 0
            or region[0] + region[2] > 1 or region[1] + region[3] > 1):
        return False
    width, height = image.size
    x, y, w, h = region
    box = (int(x * width), int(y * height), int((x+w)*width), int((y+h)*height))
    if box[2] - box[0] < 6 or box[3] - box[1] < 6:
        return False
    cropped = image.convert('RGB').crop(box)
    reds = []
    for j in range(cropped.height):
        for i in range(cropped.width):
            r, g, b = cropped.getpixel((i,j))
            if r >= 170 and r > g * 1.65 and r > b * 1.55 and g < 130:
                reds.append((i,j))
    if len(reds) < 10 or len(reds) > cropped.width*cropped.height*.55:
        return False
    xs=[x for x,_ in reds];ys=[y for _,y in reds]
    if max(xs)-min(xs) < 3 or max(ys)-min(ys) < 3:
        return False
    return True


def todo_notification_present(text: str) -> bool:
    """True only for the noninteractive 'To-do added' notification banner."""
    normalized = _words(text)
    return "to do added" in normalized and "will be turned on" in normalized


def classify_screen(text: str, image: Optional[Image.Image] = None) -> str:
    """Conservative detection with optional direct screenshot verification.

    OCR misses small UI labels, so screenshot colors supplement rather than
    replace known screen markers. Public OCR-only call remains compatible.
    An unrecognised screen is never navigated blindly.
    """
    normalized = _words(text)

    def has(term: str) -> bool:
        return " " + _words(term) + " " in " " + normalized + " "

    # This is a verified announcement ON TOP of the World Map, not a
    # navigable World Map. Check before the footer-based world detector.
    if world_announcement_text(text) and world_announcement_candidate(image):
        return "world_announcement"
    if has("Quit game"):
        return "quit_dialog"
    if has("Task List") and has("UTC Time"):
        return "task_list"
    days = sum(has(day) for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
    if (has("UTC Time") and days >= 3 and
            (has("Events") or has("Treasure Hunter") or has("Championship Prediction")
             or has("Frostdragon Tyrant"))):
        return "calendar"
    if has("Mail") and sum(has(k) for k in ("Wars", "System", "Reports", "Starred", "Alliance")) >= 3:
        return "mail"
    if has("Damage Points") and (has("Bear Hunt") or has("Raging Bear")):
        return "mail_detail"
    if has("Alliance Notice") and (has("For Alliance eyes only") or
                                    (has("like dislike") and has("notice"))):
        # The notice popup omits the chat-only Regular/Starred Notice tabs.
        # Do not mistake this foreground modal for underlying Alliance Chat.
        return "alliance_notice"
    if has("Regular Notice") or has("Starred Notice"):
        if has("Alliance Notice"):
            return "alliance_notice"
    if _visual_mail_state(image):
        return "mail"
    visual = _visual_chat_state(image)
    if visual is not None:
        return visual
    if has("Alliance Notice") and (has("Tap to enter") or has("Send")
                                   or has("left your Alliance") or has("joined the Alliance")):
        return "chat"
    if has("Chat") and has("Alliance Notice") and not has("Regular Notice"):
        return "chat" if has("Tap to enter") or has("Send") else "unknown"
    # The event/reminder banner can obscure both the Events and VIP labels.
    # A world map is still identifiable by its persistent bottom navigation.
    # The City shares the World Map's bottom bar, except its last button reads
    # "World" where the World Map's reads "City". Check it first, or the City
    # counts as the World Map and Ron parks there (no Help icon, no chat strip).
    bar_icons = sum(has(k) for k in ("Exploration", "Heroes", "Backpack", "Shop", "Alliance"))
    if bar_icons >= 3 and has("World") and not has("City") and not _visual_world_state(image):
        return "city"
    world_icons = sum(has(k) for k in ("Exploration", "Heroes", "Backpack", "Shop", "Alliance", "City"))
    if _visual_world_state(image) or world_icons >= 4 or (world_icons >= 3 and (has("Events") or has("VIP"))):
        return "world"
    # An Events header and mutually exclusive tab background colours are
    # stronger evidence than unreadable tab labels. Require the header too,
    # so these colours cannot classify a random view as Calendar.
    if has("Events"):
        selected_tab = _selected_events_tab(image)
        if selected_tab is not None:
            return selected_tab
    if has("Events") and sum(has(k) for k in ("King of Icefield", "Lucky Wheel", "Frostdragon", "Foundry Battle", "Canyon Clash")) >= 1:
        return "events"
    if has("Events") and image is not None:
        # When horizontally scrolled the visible event may have a different
        # title; verify the *top header* rather than assuming a vertical list.
        from event_tabs import header_is_events
        if header_is_events(image):
            return "events"
    return "unknown"


def recognize_fast(image: Image.Image, context: str = "") -> str | None:
    """Recognise stable screens without invoking expensive full-screen OCR.

    Only high-confidence, context-specific layouts qualify. The normal
    classifier remains the fallback whenever the expected state is unclear.
    """
    visual_chat = _visual_chat_state(image)
    if visual_chat:
        return visual_chat
    if chat_screen_visual(image):
        return "chat"
    if _visual_world_state(image):
        return "world"
    if _visual_mail_state(image):
        return "mail"
    if context in {"events", "calendar"}:
        # Events tabs share colours with a few non-Events overlays. Callers
        # must establish the Events header before relying on this hint.
        return _selected_events_tab(image)
    return None
