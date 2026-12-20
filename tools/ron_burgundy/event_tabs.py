# tools/ron_burgundy/event_tabs.py
from __future__ import annotations

__version__ = "1.0.0"

"""Find WoS event tabs by what they SHOW, not by old button coordinates.

The game's Events menu is a HORIZONTAL carousel. Scrolling the Calendar
content is a separate VERTICAL action. Never swipe the content while searching
for Foundry / Canyon; never tap an unrecognised location.

References: the WoS Google Play Events guide documents the horizontal tab strip;
the event names here are independently supported by the developer help centre
and event guides. Do not mistake web screenshots for the user's live UI.
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re
import time
import csv
import io
import subprocess

from PIL import Image, ImageOps, ImageEnhance

LOG = logging.getLogger(__name__)

# Aliases also cover common OCR omissions and screen variants.
TAB_NAMES = {
    "calendar": ("calendar", "calender"),
    "foundry": ("foundry battle", "foundry"),
    "canyon": ("canyon clash", "canyon"),
}


def _tesseract(image: Image.Image, *, psm: int = 11, tsv: bool = False):
    """Use the already-installed Tesseract executable, not a new pip dependency."""
    buffer=io.BytesIO()
    image.save(buffer,format='PNG')
    command=['tesseract','stdin','stdout','--psm',str(psm)]
    if tsv:command.append('tsv')
    try:
        result=subprocess.run(command,input=buffer.getvalue(),capture_output=True,
                              timeout=12,check=True)
        text=result.stdout.decode('utf-8','replace')
        return list(csv.DictReader(io.StringIO(text),delimiter='\t')) if tsv else text
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        LOG.warning('Tesseract unavailable; refusing to guess screen labels')
        return [] if tsv else ''


def _normal(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _match(name: str, candidate: str) -> bool:
    normalized = _normal(candidate)
    if len(normalized) < 5:
        return False
    for alias in TAB_NAMES[name]:
        expected = _normal(alias)
        if expected == normalized or (len(expected) > 6 and expected in normalized):
            return True
        if len(normalized) >= max(5, len(expected) - 3) and SequenceMatcher(None, normalized, expected).ratio() >= .83:
            return True
    return False


@dataclass(frozen=True)
class TabHit:
    target: str
    x: int
    y: int
    matched_text: str


def read_tab_labels(image: Image.Image) -> dict[str, TabHit]:
    """OCR ONLY the top tab strip; titles in the page BODY do not count.

    The returned click point is the centre of a matched tab label. Both the
    position and name must come from the current screenshot; no blind taps.
    """
    w, h = image.size
    if w < 650 or h < 1000 or not .53 <= w / h <= .75:
        return {}
    left, top, right, bottom = round(w*.045), round(h*.070), round(w*.96), round(h*.149)
    strip = image.crop((left, top, right, bottom))
    scale = 3
    enlarged = ImageEnhance.Contrast(ImageOps.grayscale(strip)).enhance(1.8)
    enlarged = enlarged.resize((strip.width*scale, strip.height*scale))
    data = _tesseract(enlarged, psm=11, tsv=True)
    words=[]
    for row in data:
        word = str(row.get('text','')).strip()
        try: confidence = float(row.get('conf','-1'))
        except (ValueError, TypeError): confidence = -1
        if word and confidence >= 16:
            x = left + (int(row['left']) + int(row['width'])/2)/scale
            y = top + (int(row['top']) + int(row['height'])/2)/scale
            words.append((word, int(x), int(y), int(row['block_num']), int(row['line_num'])))
    hits={}
    # Calendar often shows ONLY the icon when its tab is selected. OCR
    # cannot recover text that is not rendered. Match user-owned icon crops.
    icon = _calendar_icon_hit(image)
    if icon is not None:
        hits['calendar'] = icon
    # Some two-word tab names wrap or OCR as two adjacent tokens. A matching
    # candidate must be spatially close in the same row/group.
    for i, (word, x, y, block, line) in enumerate(words):
        candidates=[(word,x,y)]
        for j in (i+1, i+2):
            if j >= len(words): break
            second,sx,sy,sblock,sline=words[j]
            if abs(sx-x) > w*.25 or abs(sy-y) > h*.050: continue
            if block != sblock and abs(sy-y) > h*.015: continue
            candidates.append((word+' '+second, int((x+sx)/2), int((y+sy)/2)))
            if j == i+2 and i+1 < len(words):
                candidates.append((word+' '+words[i+1][0]+' '+second, int((x+sx)/2), int((y+sy)/2)))
        for cand,cx,cy in candidates:
            for target in TAB_NAMES:
                if target not in hits and _match(target,cand):
                    hits[target]=TabHit(target,max(round(w*.06),min(round(w*.94),cx)),
                                         max(round(h*.075),min(round(h*.14),cy)),cand)
    return hits



def _calendar_icon_hit(image: Image.Image) -> TabHit | None:
    """Find known icon using Pillow only (also works in Pi's minimal venv).

    Reference crops come from actual user-owned Events screenshots, with both
    selected/unselected appearances. Normalised pixel scoring is bounded to
    the top strip; contents elsewhere cannot be mistaken for the tab.
    """
    from pathlib import Path
    from PIL import ImageChops, ImageStat

    w,h=image.size
    left,top,right,bottom=round(w*.06),round(h*.08),round(w*.94),round(h*.145)
    factor=.30
    region=image.convert('RGB').crop((left,top,right,bottom))
    small=region.resize((round(region.width*factor),round(region.height*factor)))
    best=(1.0,None)
    for path in (Path(__file__).parent/'assets'/'icons').glob('calendar_*.png'):
        with Image.open(path) as sample:
            tw=max(5,round(sample.width*w/1200*factor))
            th=max(5,round(sample.height*h/1920*factor))
            if tw>=small.width or th>=small.height: continue
            template=sample.convert('RGB').resize((tw,th))
        # ~12,000 small 22x14 pixel comparisons; no numpy/cv2 needed.
        for y in range(small.height-th+1):
            for x in range(small.width-tw+1):
                diff=ImageChops.difference(small.crop((x,y,x+tw,y+th)),template)
                error=sum(ImageStat.Stat(diff).mean)/3/255
                if error < best[0]: best=(error,(x,y,tw,th))
    if best[0] > .10 or best[1] is None:return None
    x,y,tw,th=best[1]
    return TabHit('calendar',round(left+(x+tw/2)/factor),
                  round(top+(y+th/2)/factor),'calendar icon')


def header_is_events(image: Image.Image) -> bool:
    """Check the actual Events header; no assumptions based on game tab colours."""
    w,h=image.size
    crop=image.crop((round(w*.14), round(h*.005), round(w*.65), round(h*.068)))
    text=_tesseract(crop.resize((crop.width*2,crop.height*2)),psm=6)
    return _normal(text).find('events') >= 0


def calendar_grid_visible(image: Image.Image) -> bool:
    w,h=image.size
    crop=image.crop((round(w*.05),round(h*.155),round(w*.94),round(h*.31)))
    text=_tesseract(crop.resize((crop.width*2,crop.height*2)),psm=11).casefold()
    days=sum(bool(re.search(r'\b'+day+r'\b',text)) for day in ('mon','tue','wed','thu','fri','sat','sun'))
    if ('utc' in text and ('time' in text or days >= 3)) or days >= 5:
        return True
    from screen_state import _selected_events_tab
    return _selected_events_tab(image) == 'calendar'


class EventTabFinder:
    """Bounded horizontal discovery; checks both directions and screen changes.

    Tablet interface: screen(), swipe(x1,y1,x2,y2,duration_ms), tap(x,y).
    """
    def __init__(self, tablet, *, pause=time.sleep, max_swipes: int = 12, vision=None):
        self.tablet=tablet
        self.pause=pause
        if vision is None:
            from vision_fallback import VisionFallback
            vision=VisionFallback.from_environment()
        self.vision=vision
        self.max_swipes=max(1,min(int(max_swipes),20))
        self.seen: set[str]=set()

    def _swipe(self, direction: str, size: tuple[int,int]) -> None:
        w,h=size
        # y=0.11 is the Events TAB strip; y>=.30 could scroll another panel.
        x1,x2=(.80,.22) if direction=='left' else (.22,.80)
        self.tablet.swipe(round(w*x1),round(h*.110),round(w*x2),round(h*.110),340)
        self.pause(.36)

    def find(self, target: str, *, tap: bool = True) -> bool:
        if target not in TAB_NAMES:
            raise ValueError(f'Unsupported Events tab: {target}')
        start=self.tablet.screen()
        if not header_is_events(start):
            LOG.warning('Events search refused: Events heading is absent')
            return False
        # Calendar is the leftmost tab on the user's screenshot; other events
        # may be to its right. Search the most likely direction first.
        directions=('right','left') if target=='calendar' else ('left','right')
        previous=None
        for direction in directions:
            repeats=0
            for _ in range(self.max_swipes+1):
                frame=self.tablet.screen()
                if not header_is_events(frame):
                    LOG.warning('Events header disappeared; stopping horizontal search')
                    return False
                hits=read_tab_labels(frame)
                # Vision is only considered if a local match failed. A valid
                # suggested point is STILL verified against destination state.
                if target not in hits and self.vision is not None:
                    candidate=self.vision.locate(frame,target)
                    if candidate:
                        hits[target]=TabHit(target,candidate[0],candidate[1],'vision-reviewed tab')
                self.seen.update(hits)
                if target=='calendar' and calendar_grid_visible(frame):
                    return True
                if target in hits:
                    if not tap:
                        return True
                    hit=hits[target]
                    self.tablet.tap(hit.x,hit.y)
                    self.pause(.48)
                    dest=self.tablet.screen()
                    if not header_is_events(dest):
                        LOG.error('%s tap left Events unexpectedly',target)
                        return False
                    if target=='calendar':
                        return calendar_grid_visible(dest)
                    # Verify content title, not merely a small top tab label.
                    if content_has_event(dest,target):
                        return True
                    LOG.warning('Selected %s tab did not show its expected panel',target)
                    return False
                small=frame.crop((round(frame.width*.06),round(frame.height*.075),
                                  round(frame.width*.94),round(frame.height*.14))).resize((130,24))
                fingerprint=small.tobytes()
                if fingerprint==previous:
                    repeats+=1
                    if repeats >= 2:break
                else:
                    repeats=0
                previous=fingerprint
                self._swipe(direction, frame.size)
        LOG.info('Event tab %s not visible after bounded left/right search',target)
        return False


def content_has_event(image: Image.Image, target: str) -> bool:
    if target not in ('foundry','canyon'):
        return False
    w,h=image.size
    crop=image.crop((round(w*.045),round(h*.15),round(w*.95),round(h*.46)))
    text=_tesseract(crop.resize((crop.width*2,crop.height*2)),psm=11)
    return any(_normal(alias) in _normal(text) for alias in TAB_NAMES[target])
