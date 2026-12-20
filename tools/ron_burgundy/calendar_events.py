# tools/ron_burgundy/calendar_events.py
from __future__ import annotations

__version__ = '1.2.1'

"""Read-only Calendar event collection, with honest confidence levels.

Screenshots come from the tablet. The coloured timeline gives *visible dates*,
not exact UTC start/end times. Only a verifiable event details capture can
supply timestamps; uncertain details stay pending rather than being invented.
"""

import hashlib
import io
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image, ImageChops, ImageStat
from event_rules import event_names, match as event_rule_match

KNOWN = (
    'Treasure Hunter', 'Treasure Warrant', 'Frostdragon Tyrant',
    "Dragonborn's Truck", "Champions' Eve", 'Frostwind Journey',
    'Championship Prediction', 'Dreamscape Memory', 'Exclusive Gear Forge',
    'Hero Ascension Training', 'Shining City Pack', 'Hero Rally',
    'Journey Treasures', 'Hall of Chiefs', 'Alliance Championship',
    'Crazy Joe', 'Fortress Battles', 'Brothers in Arms', 'Wild Brawl',
    'Mercenary Prestige', 'King of Icefield', 'Frostfire Mine',
    'Foundry Battle', 'Canyon Clash', 'Lucky Wheel', 'State of Power',
    'Alliance Mobilization', 'Tundra Arms League', 'Vision of Dawn',
    'Hall of Heroes', 'Frosty Fortune', 'Bear Hunt', 'Hero Rally',
)

DATE_FULL = re.compile(r'(?<!\d)(20\d{2})\s*[-/.]\s*(0?[1-9]|1[0-2])\s*[-/.]\s*([0-3]?\d)\s*(?:[,T ]+|\s+)([0-2]?\d)\s*[:：]\s*([0-5]\d)(?!\d)')
DATE_SHORT = re.compile(r'(?<!\d)(0?[1-9]|1[0-2])\s*[/.-]\s*([0-3]?\d)\s+(\d{1,2})\s*[:：]\s*([0-5]\d)(?!\d)')
CLOCK = re.compile(r'UTC\s*Time\s*(20\d{2})[-/.](\d\d)[-/.](\d\d)', re.I)
INVALID_LABEL = re.compile(r'^(?:events|utc time|deals|calendar|alliance|see in.game|time|\d+)$',re.I)


def normalize_name(value: str) -> str:
    return re.sub(r'[^a-z0-9]', '', value.casefold().replace('’', "'"))


def match_event(raw: str) -> tuple[str, float]:
    text = ' '.join(raw.replace('’', "'").split()).strip(' -_>.,!|')
    if not text or INVALID_LABEL.match(text):
        return '', 0.0
    names = {normalize_name(name): event_rule_match(name)[0] for name in event_names(include_aliases=True)}
    key = normalize_name(text)
    if key in names:
        return names[key], 1.0
    # Documented OCR variants from real tablet screenshots.
    if "airescurevvsrrant" in key or "wairescurevvsrrant" in key:
        return "Treasure Warrant", .78
    chosen, score = '', 0.0
    for name in event_names(include_aliases=True):
        n = normalize_name(name)
        if len(key) < 5:
            continue
        ratio = SequenceMatcher(None, key, n).ratio()
        if ratio > score:
            score, chosen = ratio, name
    if score >= .72:
        return chosen, round(score,2)
    if len(text) >= 7 and len(text) <= 60 and re.search(r'[a-zA-Z]{4}',text):
        return text, 0.35
    return '', 0.0


def read_text(image: Image.Image, psm: int = 7, scale: int = 2) -> str:
    """Use the existing tesseract executable; never install another OCR stack."""
    if image.width < 2 or image.height < 2:
        return ''
    if scale != 1:
        image = image.resize((image.width*scale,image.height*scale))
    buf = io.BytesIO()
    image.save(buf, format='PNG')
    try:
        process = subprocess.run(['tesseract','stdin','stdout','--psm',str(psm)],
                                 input=buf.getvalue(),stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL,timeout=8,check=False)
        return process.stdout.decode('utf-8','replace').strip() if process.returncode == 0 else ''
    except (OSError,subprocess.TimeoutExpired):
        return ''


def _vivid(pixel: tuple[int,int,int]) -> bool:
    r,g,b=pixel[:3]
    # Ignore the cyan grid background, highlighted day and muted section lines.
    if r>=135 and g>=190 and b>=185:
        return False
    return ((r>155 and g>110 and b<155 and r>g*1.10) or
            (g>95 and g>r*1.18 and g>b*.92 and r<170) or
            (b>125 and b>r*1.38 and b>g*1.07 and r<130) or
            (r>155 and r>g*1.28 and r>b*1.3 and g<160))


def _bands(image: Image.Image) -> list[tuple[int,int,int,int]]:
    """Detect horizontal coloured bars, ignoring static coloured screen borders."""
    small=image.convert('RGB').resize((300,480))
    px=small.load()
    rows=[]
    for y in range(148,455,2):
        # Reconstruct continuous bands through icons and lettering, but don't
        # join distant events. Start searching inside the calendar grid.
        active=[x for x in range(19,287) if _vivid(px[x,y])]
        runs=[]
        for x in active:
            if runs and x-runs[-1][-1] <= 15:
                runs[-1].append(x)
            else:
                runs.append([x])
        runs=[(r[0],r[-1]) for r in runs if r[-1]-r[0]>=22]
        if runs:
            lo,hi=max(runs,key=lambda r:r[1]-r[0])
            rows.append((y,lo,hi))
    groups=[]
    for item in rows:
        if groups:
            previous=groups[-1][-1]
            delta=item[0]-previous[0]
            # A real blank separator between two coloured rows can be a
            # heading boundary or a second event. The old <=4 rule merged
            # both. Only bridge a missed scan line if coloured pixels still
            # connect the two horizontal bands.
            overlap_left=max(previous[1],item[1])
            overlap_right=min(previous[2],item[2])
            bridge=False
            if delta==4 and overlap_right-overlap_left>=15:
                mid=(previous[0]+item[0])//2
                stride=max(1,(overlap_right-overlap_left)//9)
                bridge=sum(_vivid(px[x,mid]) for x in
                           range(overlap_left,overlap_right+1,stride))>=2
            if delta<=2 or bridge:
                groups[-1].append(item)
                continue
        groups.append([item])
    out=[]
    for group in groups:
        # Short, fully-visible event bars may occupy only two sampled rows.
        # Requiring three silently excluded compact entries after headings.
        if len(group)<2:
            continue
        widest=max(group,key=lambda p:p[2]-p[1])
        y=(group[0][0]+group[-1][0])//2
        lo,hi=widest[1],widest[2]
        if hi-lo<22 or not 152<=y<=453:
            continue
        out.append((round(lo*image.width/300),round(y*image.height/480),
                    round(hi*image.width/300),round(len(group)*2*image.height/480)))
    # Each band is already a distinct contiguous coloured region. The old
    # 32-pixel centre-distance cleanup silently deleted legitimate adjacent
    # events, notably the first event after a heading. Do not collapse them.
    return out


def _week_start(image: Image.Image, observed_utc: str | None = None) -> date | None:
    width,height=image.size
    line=read_text(image.crop((int(width*.15),int(height*.195),int(width*.85),int(height*.275))),psm=6)
    match=CLOCK.search(line)
    if not match:
        # The banner may be split into two OCR lines.
        match=CLOCK.search(' '.join(line.split()))
    if match:
        today=date(*map(int,match.groups()))
    elif observed_utc:
        today=datetime.fromisoformat(observed_utc.replace("Z", "+00:00")).date()
    else:
        return None
    # Read the LEFTMOST date heading, instead of assuming Monday/Sunday.
    left=read_text(image.crop((int(width*.075),int(height*.27),int(width*.2),int(height*.335))),psm=6,scale=3)
    daymatch=re.search(r'(?<!\d)(0?[1-9]|1[0-2])\s*/\s*([0-3]?\d)(?!\d)',left)
    if not daymatch:
        return None
    month,day=map(int,daymatch.groups())
    for year in (today.year-1,today.year,today.year+1):
        try:
            first=date(year,month,day)
        except ValueError:
            continue
        if -1 <= (today-first).days <= 7:
            return first
    return None


def inspect_page(image: Image.Image, *, observed_utc: str | None = None, max_items: int=14, identify: bool = True) -> list[dict]:
    """Find bars and identify names; visible day-range is only approximate."""
    width,height=image.size
    start_day=_week_start(image, observed_utc)
    results=[]
    for left,y,right,bar_height in _bands(image):
        if y<int(height*.320) or y>int(height*.930):
            continue
        # Keep OCR focused on this bar's title, not the preceding heading.
        # A 5%-height text strip could include an adjacent row on a compact
        # list; the colour-band height supplies a tighter, scalable region.
        text_half=max(12,min(round(height*.016),round(bar_height*.85)))
        top=max(int(height*.318),y-text_half)
        bottom=min(int(height*.936),y+text_half)
        snippet=image.crop((round(width*.05),top,round(width*.96),bottom))
        if identify:
            tests=[match_event(read_text(snippet,psm=psm,scale=2)) for psm in (7,11)]
            title,confidence=max(tests,key=lambda x:x[1])
        else:
            title,confidence="",0.0
        first_day=last_day=None
        if start_day:
            # Seven calendar columns across the grid, without assigning hours.
            grid_l, grid_r=.067*width,.957*width
            step=(grid_r-grid_l)/7
            index1=max(0,min(6,int((max(left,grid_l)-grid_l)/step)))
            index2=max(0,min(6,int((min(right,grid_r-1)-grid_l)/step)))
            first_day=(start_day+timedelta(days=index1)).isoformat()
            last_day=(start_day+timedelta(days=index2)).isoformat()
        # Hash the FULL coloured row including its label, not just the small
        # left icon (different events often share an icon and colour).
        # Locate the actual bar edges in ORIGINAL pixels: the downscaled band
        # detector rounds centres differently after a scroll, so hashing a
        # centre-based crop repeatedly treated the SAME row as a new event.
        pixels=image.load()
        sampling_x=[min(width-1,max(0,round(left+(right-left)*f)))
                    for f in (.14,.42,.72,.90)]
        def in_bar(position):
            return sum(_vivid(pixels[x,position]) for x in sampling_x)>=1
        anchor=y
        if not in_bar(anchor):
            anchor=next((p for d in range(1,9)
                         for p in (y-d,y+d) if 0<=p<height and in_bar(p)),y)
        top_edge=bottom_edge=anchor
        # Short, bounded searches never wander into a different list section.
        search_limit=round(height*.035)
        for _ in range(search_limit):
            if top_edge<=0 or not in_bar(top_edge-1):break
            top_edge-=1
        for _ in range(search_limit):
            if bottom_edge>=height-1 or not in_bar(bottom_edge+1):break
            bottom_edge+=1
        identity=image.crop((round(width*.075),top_edge,
                             min(width,round(width*.75)),bottom_edge+1))
        digest=hashlib.sha256(identity.resize((180,24)).tobytes()).hexdigest()[:16]
        results.append({'title':title,'recognition':confidence,'tap':[round((left+right)/2),y],
                        'visible_start_date':first_day,'visible_end_date':last_day,
                        'bar_clipped_left':left <= grid_l+step*.2 if start_day else True,
                        'bar_starts_here':left > grid_l+step*.2 if start_day else False,
                        'bar_id':digest})
        if len(results)>=max_items:
            break
    return results


def parse_details(text: str, title_hint: str, *, observed_utc: str) -> dict:
    """Require two sane OCR timestamps before marking an event as confirmed."""
    # Remove the always-visible UTC CLOCK banner; it is NOT an event start.
    text=re.sub(r'UTC\s*Time\s*20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?', ' ',text,flags=re.I)
    text=' '.join(text.replace('：',':').split())
    observed=datetime.fromisoformat(observed_utc.replace('Z','+00:00'))
    found=[]
    for m in DATE_FULL.finditer(text):
        year,month,day,hour,minute=map(int,m.groups())
        try:
            instant=datetime(year,month,day,tzinfo=timezone.utc)+timedelta(hours=hour,minutes=minute)
            if abs((instant-observed).days)<=370:
                found.append(instant)
        except ValueError:
            pass
    if not found:
        for m in DATE_SHORT.finditer(text):
            month,day,hour,minute=map(int,m.groups())
            try:
                year=observed.year
                instant=datetime(year,month,day,tzinfo=timezone.utc)+timedelta(hours=hour,minutes=minute)
                if abs((instant-observed).days)>180:
                    instant=instant.replace(year=year+(-1 if instant>observed else 1))
                found.append(instant)
            except ValueError:
                pass
    unique=[]
    for f in found:
        if not unique or f!=unique[-1]:
            unique.append(f)
    start=end=None
    status='needs_review'
    if len(unique)>=2 and unique[0]<unique[1] and (unique[1]-unique[0]).days<=90:
        start=unique[0].isoformat().replace('+00:00','Z')
        end=unique[1].isoformat().replace('+00:00','Z')
        status='times_from_popup'
    return {'title':title_hint,'start_utc':start,'end_utc':end,'status':status,
            'detail_text':text[:2500]}


def popup_visible(image: Image.Image) -> bool:
    """Confirm the large pale event-details card, not ordinary animated grid changes.

    Measured against seven real 2026-10-22 game captures: true popups occupied
    26–33% of this central region; bare Calendar pages occupied under 1%.
    A conservative 12% threshold refuses uncertain screens rather than pressing Back.
    """
    im=image.convert('RGB').resize((200,320))
    px=im.load()
    white=0
    total=0
    for y in range(54,262,2):
        for x in range(34,160,2):
            red,green,blue=px[x,y]
            total+=1
            white+=(red>207 and green>216 and blue>216)
    return white/max(1,total)>.12


def screen_changed(before: Image.Image, after: Image.Image) -> bool:
    if before.size != after.size:
        return True
    w,h=before.size
    box=(int(w*.12),int(h*.30),int(w*.88),int(h*.83))
    small_a=before.crop(box).resize((72,96)).convert('L')
    small_b=after.crop(box).resize((72,96)).convert('L')
    return ImageStat.Stat(ImageChops.difference(small_a,small_b)).mean[0]>10.0


def names_from_page(image: Image.Image, observed_utc: str) -> list[dict]:
    """Read named events on the whole Calendar page and associate nearby bars.

    One TSV OCR pass avoids dozens of OCR calls during navigation. Only a
    coloured row within 50 pixels can supply an approximate visible day span.
    """
    import csv
    w,h=image.size
    left,top,right,bottom=round(w*.055),round(h*.33),round(w*.958),round(h*.93)
    area=image.crop((left,top,right,bottom))
    factor=2
    area=area.resize((area.width*factor,area.height*factor))
    buf=io.BytesIO();area.save(buf,format='PNG')
    try:
        proc=subprocess.run(['tesseract','stdin','stdout','--psm','11','tsv'],
               input=buf.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
               timeout=12,check=False)
        if proc.returncode:
            return []
    except (OSError,subprocess.TimeoutExpired):
        return []
    lines={}
    for item in csv.reader(io.StringIO(proc.stdout.decode('utf-8','replace')),delimiter='\t',quoting=csv.QUOTE_NONE):
        if len(item)<12 or not item[11].strip() or not item[0].isdigit() or item[0]=='6':
            continue
        if item[0]=='5':
            try:
                idx=(item[2],item[3],item[4]);y=top+(int(item[7])+int(item[9])/2)/factor
            except (ValueError,IndexError):
                continue
            lines.setdefault(idx,[]).append((item[11],y))
    bands=inspect_page(image,observed_utc=observed_utc,identify=False)
    output={}
    for words in lines.values():
        raw=' '.join(x[0] for x in words)
        title,score=match_event(raw)
        if not title or score<.7:
            continue
        y=sum(p[1] for p in words)/len(words)
        nearest=min((b for b in bands if abs(b['tap'][1]-y)<=50),
                    key=lambda b:abs(b['tap'][1]-y),default=None)
        row={'title':title,'recognition':score,'tap':None,'bar_id':None,
             'visible_start_date':nearest['visible_start_date'] if nearest else None,
             'visible_end_date':nearest['visible_end_date'] if nearest else None,
             'bar_clipped_left':nearest.get('bar_clipped_left',True) if nearest else True,
             'bar_starts_here':nearest.get('bar_starts_here',False) if nearest else False}
        key=title.casefold()
        old=output.get(key)
        if not old or (row['visible_start_date'] and not old['visible_start_date']):
            output[key]=row
    return list(output.values())


def title_from_detail(raw_text: str, fallback: str = '') -> str:
    # The popup overlays the event list: full-screen OCR can also recognise
    # other event titles behind it. The title next to the popup's date range
    # is more reliable than the longest title anywhere on screen.
    title,confidence=match_event(fallback)
    if confidence >= .85:
        return title
    stamp=DATE_FULL.search(raw_text) or DATE_SHORT.search(raw_text)
    if stamp:
        near=normalize_name(raw_text[max(0,stamp.start()-200):stamp.start()])
        closest=[(near.rfind(normalize_name(name)),name) for name in KNOWN
                 if normalize_name(name) in near]
        if closest:
            return event_rule_match(max(closest)[1])[0]
    norm=normalize_name(raw_text)
    for name in sorted(event_names(include_aliases=True),key=len,reverse=True):
        if normalize_name(name) in norm:
            return event_rule_match(name)[0]
    return title if confidence>=.65 else ''


def build_entry(page: dict, detail: dict | None = None, *, observed_utc: str) -> dict | None:
    """Build a schedule entry from visual evidence, not inferred exact hours."""
    detail=detail or {}
    name=title_from_detail(detail.get('text',''),page.get('title',''))
    if not name:
        return None
    parsed=parse_details(detail.get('text',''),name,observed_utc=observed_utc)
    result={
        'title':name,
        'start_utc':parsed['start_utc'],
        'end_utc':parsed['end_utc'],
        'visible_start_date':page.get('visible_start_date'),
        'visible_end_date':page.get('visible_end_date'),
        'recognition':page.get('recognition',0.0),
        'bar_clipped_left':page.get('bar_clipped_left',True),
        'bar_starts_here':page.get('bar_starts_here',False),
        'status':parsed['status'] if parsed['start_utc'] else ('visible_days_only' if page.get('visible_start_date') else 'needs_review'),
        # The calendar grid exposes rough day coverage, not an exact event start.
        # Only timestamps from an actual details popup are publishable.
        'time_evidence':'detail_popup' if parsed['status']=='times_from_popup' else 'calendar_grid',
        'detail_text':parsed['detail_text'] if detail.get('text') else '',
        'observed_utc':observed_utc,
    }
    # No exact UTC if the screenshot doesn't show two ordered timestamps.
    return result
