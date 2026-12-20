# tools/ron_burgundy/survey.py
from __future__ import annotations

__version__ = "2.5.5"

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from pi_agent import ocr_image
from screen_state import classify_screen, todo_notification_present, selected_mail_tab, recognize_fast
from features import enabled_scans, execute_capture
from calendar_scan import CalendarCoverage
from navigation import NavigationEngine


class ScreenMismatch(RuntimeError):
    pass


class Survey:
    """One-click bounded route survey; no typing, claim, delete, Go or game posting.

    It saves each raw screenshot + OCR report for troubleshooting. An unexpected
    screen halts the tour instead of tapping additional unknown coordinates.
    Routes are staged but not enabled until each intended transition is seen.
    """

    def __init__(self, tablet, destination: Path, *, pause=lambda seconds: time.sleep(seconds), calibration=None):
        self.tablet, self.destination, self.pause = tablet, destination, pause
        self.calibration = calibration or {}
        self.destination.mkdir(parents=True, exist_ok=True)
        self.observed: list[dict] = []
        self.routes = {}
        self.current = "unknown"
        self.size = (1200, 1920)
        self.last_text = ""
        self.last_frame = None
        self.readings: list[dict] = []
        self._started_monotonic = time.monotonic()
        self.navigator = NavigationEngine(self.tablet, sleep=self.pause, calibration=self.calibration,
                                          read_text=lambda im: ocr_image(im, None, 11, scale=1.0))
        self.calendar_coverage = "not_scanned"
        self.event_catalog = {}
        self.detail_attempts = 0
        self._seen_bar_ids: set[str] = set()
        self.details_captured = 0

    def capture(self, label: str, *, expects: tuple[str, ...] = ()) -> str:
        """Capture evidence promptly. Defer content OCR until AFTER navigation.

        Fast visual checks drive navigation; ambiguity receives bounded, cropped
        recognition OCR. All information OCR runs independently in postprocessing.
        """
        started = time.monotonic()
        state = "unknown"
        image = None
        for attempt in range(2 if expects else 1):
            if attempt:
                self.pause(.18)
            image = self.tablet.screen()
            self.size = image.size
            if image.width < 500 or image.height < 900 or image.width >= image.height:
                raise ScreenMismatch("Tablet is not in the expected portrait layout")
            preferred = "calendar" if label.startswith("calendar_") else ("events" if label == "events_open" else "")
            state = recognize_fast(image, context=preferred) or self.navigator.state(image, context=preferred)
            # Events and Calendar share a tab layout; independently verify the
            # Events heading on entry, rather than trusting colours alone.
            if preferred and state in ("events", "calendar") and label in ("events_open", "calendar_tab"):
                header = ocr_image(image, [0, 0, min(720, image.width), min(240, image.height)], 11, scale=1.0)
                if "events" not in header.casefold():
                    state = "unknown"
            if state == "unknown" and label == "task_list":
                head = ocr_image(image, [40, round(image.height*.18), round(image.width*.94), round(image.height*.17)], 6, scale=1.0)
                if "task list" in head.casefold():
                    state = "task_list"
            if state == "unknown" and label in ("mail_open", "mail_alliance", "mail_system"):
                # A positive five-tab visual signature is more reliable than
                # OCR of the small Mail heading, which often drops its letters.
                if self.navigator.state(image) == "mail":
                    state = "mail"
            if state == "unknown" or (expects and state not in expects):
                # Only use fallback full-image OCR on genuine ambiguity.
                text = ocr_image(image, None, 11, scale=1.0)
                state = classify_screen(text, image)
                if state == "unknown":
                    state = classify_screen(ocr_image(image, None, 11, scale=1.3), image)
            if not expects or state in expects:
                break
        self.last_frame = image
        filename = f"{len(self.observed)+1:02d}_{re.sub(r'[^a-z0-9_-]', '_', label.lower())}"
        image.save(self.destination / (filename + ".png"), compress_level=1)
        # Keep the familiar companion text file, filled during offline OCR.
        (self.destination / (filename + ".txt")).touch()
        self.observed.append({
            "label": label, "state": state, "screenshot": filename + ".png",
            "expected": list(expects),
            "utc": datetime.now(timezone.utc).isoformat(),
            "capture_seconds": round(time.monotonic() - started, 2),
            "elapsed_seconds": round(time.monotonic() - self._started_monotonic, 2),
        })
        self.current = state
        if expects and state not in expects:
            raise ScreenMismatch(f"After {label}: expected {', '.join(expects)}, detected {state}. Further taps stopped.")
        return state

    @staticmethod
    def process_evidence(folder: Path, observations: list[dict], *, ocr=ocr_image) -> list[dict]:
        """Read saved screenshots offline; no tablet access or game interaction."""
        from readings import extract_readings
        from PIL import Image
        readings = []
        for item in observations:
            label, state = item["label"], item["state"]
            if not (label == "starting_screen" or label.startswith("calendar_page_") or
                    label in ("task_list", "mail_alliance", "mail_system")):
                continue
            if (label == "starting_screen" and state != "chat") or (label.startswith("calendar_page_") and state != "calendar") or (label == "task_list" and state != "task_list") or (label.startswith("mail_") and state != "mail"):
                continue
            with Image.open(folder / item["screenshot"]) as im:
                w, h = im.size
                if label == "starting_screen":
                    crop = [round(w*.04), round(h*.18), round(w*.92), round(h*.75)]
                elif label.startswith("calendar_page_"):
                    crop = [round(w*.04), round(h*.19), round(w*.92), round(h*.75)]
                elif label.startswith("mail_"):
                    crop = [round(w*.04), round(h*.10), round(w*.92), round(h*.80)]
                else:
                    crop = [round(w*.04), round(h*.21), round(w*.92), round(h*.70)]
                result = ocr(im, crop, 11, scale=1.5)
            (folder / Path(item["screenshot"]).with_suffix(".txt")).write_text(result, encoding="utf-8")
            readings.extend(extract_readings(label, state, result, datetime.fromisoformat(item["utc"])))
        return readings

    def _capture_calendar_details(self, page_number: int, frame) -> None:
        """Click detected coloured bars; save changed detail screens for offline OCR.

        No fixed coordinates, no Go/claim buttons, bounded and deduplicated taps.
        """
        from calendar_events import inspect_page, popup_visible
        from screen_state import recognize_fast
        # No Tesseract on the tablet-navigation path. Details are OCR'd offline.
        candidates=inspect_page(frame, observed_utc=datetime.now(timezone.utc).isoformat(),
                                max_items=20, identify=False)
        for candidate in candidates:
            if self.detail_attempts>=64:
                break
            # Reject strips whose centre lies outside the content region.
            x,y=candidate['tap']
            if not (.07*self.size[0]<=x<=.92*self.size[0] and
                    .325*self.size[1]<=y<=.93*self.size[1]):
                continue
            if candidate['bar_id'] in self._seen_bar_ids:
                continue
            self._seen_bar_ids.add(candidate['bar_id'])
            self.detail_attempts+=1
            self.tablet.tap(x,y)
            self.pause(.38)
            after=self.tablet.screen()
            if not popup_visible(after):
                if recognize_fast(after,'calendar')!='calendar':
                    raise ScreenMismatch('Unexpected Calendar screen after tapping event')
                frame=after
                continue
            name=f"calendar_detail_{self.details_captured+1}"
            filename=f"{len(self.observed)+1:02d}_{name}.png"
            after.save(self.destination / filename, compress_level=1)
            (self.destination / filename.replace('.png','.txt')).touch()
            self.observed.append({'label':name, 'state':'event_detail_unverified',
                'screenshot':filename, 'utc':datetime.now(timezone.utc).isoformat(),
                'calendar_page':page_number,'bar':candidate, 'expected':[],
                'capture_seconds':0,'elapsed_seconds':round(time.monotonic()-self._started_monotonic,2)})
            self.details_captured+=1
            # Back is safe; never press popup actions. Verify the actual grid.
            self.tablet.back()
            self.pause(.35)
            restored=self.tablet.screen()
            if recognize_fast(restored,'calendar')!='calendar':
                raise ScreenMismatch('Calendar detail did not return to Calendar; stopped safely')
            frame=restored
        self.last_frame=frame

    @staticmethod
    def process_calendar_schedule(folder: Path, observations: list[dict]) -> list[dict]:
        """Create deduplicated event records from screenshots; no ADB access."""
        from calendar_events import inspect_page, names_from_page, build_entry, read_text
        from PIL import Image
        pages={}
        details={}
        for item in observations:
            label=item.get('label','')
            if label.startswith('calendar_page_') and item.get('state')=='calendar':
                with Image.open(folder/item['screenshot']) as im:
                    bars=inspect_page(im, observed_utc=item['utc'])
                    # OCR full content for titles the per-bar crop cannot read.
                    extra=names_from_page(im, item['utc'])
                known={b['title'].casefold() for b in bars if b['title']}
                bars.extend(e for e in extra if e['title'].casefold() not in known)
                pages[int(label.rsplit('_',1)[-1])]=(item,bars)
            if label.startswith('calendar_detail_'):
                with Image.open(folder/item['screenshot']) as im:
                    w,h=im.size
                    # A popup may be a central modal OR an event information page.
                    area=im.crop((round(w*.06),round(h*.12),round(w*.95),round(h*.90)))
                    text=read_text(area,psm=11,scale=2)
                (folder/Path(item['screenshot']).with_suffix('.txt')).write_text(text,encoding='utf-8')
                details.setdefault((item.get('calendar_page'),item['bar'].get('bar_id')),[]).append(text)
        merged={}
        for page,(item,bars) in pages.items():
            for bar in bars:
                matches=details.get((page,bar['bar_id']),[])
                # Retain only sufficiently recognised event names. Unknowns are
                # counted in the scan report but not assigned invented titles.
                record=build_entry(bar,{'text':matches[0]} if matches else None,
                                   observed_utc=item['utc'])
                if not record:
                    continue
                key=(record['title'].casefold(),record.get('start_utc') or item['utc'][:10])
                prior=merged.get(key)
                rank=lambda x: 2 if x['status']=='times_from_popup' else 1 if x.get('visible_start_date') else 0
                if not prior or rank(record)>rank(prior):
                    merged[key]=record
        return list(merged.values())

    def touch(self, x_fraction: float, y_fraction: float, label: str, target: str = ""):
        # Only called from known previously verified game screens.
        if target and target in self.calibration.get("buttons", {}):
            from calibration import button_center
            x, y = button_center({"calibration": self.calibration}, target, self.size)
        else:
            x, y = round(self.size[0] * x_fraction), round(self.size[1] * y_fraction)
        self.tablet.tap(x, y)
        self.pause(0.50)
        return ({"target": target, "wait": 0.50, "expect": label}
                if target and target in self.calibration.get("buttons", {})
                else {"tap": [x, y], "wait": 0.50, "expect": label})

    def back(self):
        self.tablet.back()
        self.pause(0.45)
        return {"back": True, "wait": 0.45}

    def to_world(self):
        route = []
        if self.current == "world":
            return route
        if self.current not in ("chat", "calendar", "events", "task_list", "mail", "alliance_notice"):
            raise ScreenMismatch(f"Cannot safely return from unknown state {self.current}")
        for attempt in range(3):
            route.append(self.back())
            previous = self.current
            state = self.capture(f"return_world_{attempt+1}")
            if state == previous:
                raise ScreenMismatch("Back caused no recognisable screen change; stopped safely")
            if state == "world":
                return route
            if state not in ("chat", "calendar", "events", "task_list", "mail", "alliance_notice"):
                break
        raise ScreenMismatch("Could not verify world map on return; stopped")

    def to_chat(self):
        route = self.to_world()
        # World-map preview visible just above bottom controls in portrait.
        route.append(self.touch(0.34, 0.885, "chat", "chat_preview"))
        self.capture("return_chat", expects=("chat",))
        return route

    def calendar(self):
        opening = self.to_world()
        opening.append(self.touch(0.880, 0.127, "events", "events_button"))
        state = self.capture("events_open", expects=("events", "calendar"))
        if state == "events":
            # Tabs across the top scroll HORIZONTALLY. Calendar contents
            # (below the date row) scroll VERTICALLY. Search the live tabs.
            from event_tabs import EventTabFinder
            finder = EventTabFinder(self.tablet, pause=self.pause)
            if not finder.find("calendar"):
                raise ScreenMismatch("Calendar tab was not found or verified after horizontal search")
            self.capture("calendar_tab", expects=("calendar",))
        # Always persist the screen-aware tab search, even when the tab
        # happened to be preselected during this survey.
        opening.append({"event_tab": "calendar", "wait": .2, "expect": "calendar"})
        self.routes["calendar.open"] = opening
        coverage = CalendarCoverage(max_pages=16)
        for index in range(coverage.max_pages):
            self.capture(f"calendar_page_{index+1}", expects=("calendar",))
            frame=self.last_frame
            verdict = coverage.observe(frame)
            if verdict == "end":
                break
            self._capture_calendar_details(index+1, frame)
            if index < coverage.max_pages - 1:
                # Overlapping short swipes reduce the risk of skipping bars.
                x = round(self.size[0]*.53)
                self.tablet.swipe(x, round(self.size[1]*.72),
                                  x, round(self.size[1]*.47), duration_ms=260)
                self.pause(.20)
        self.calendar_coverage = coverage.coverage_status
        self.routes["calendar.return"] = self.to_chat()

    def events_catalog(self):
        """Probe available Foundry/Canyon tabs, without registration actions.

        Absent events are normal; report unavailable, not navigation failure.
        """
        from event_tabs import EventTabFinder
        observed={}
        for name in ('foundry', 'canyon'):
            opening=self.to_world()
            opening.append(self.touch(.880,.127,'events','events_button'))
            self.capture('events_probe_'+name,expects=('events','calendar'))
            finder=EventTabFinder(self.tablet,pause=self.pause)
            found=finder.find(name)
            observed[name]={'visible':bool(found),'seen_tabs':sorted(finder.seen)}
            if found:
                self.capture('event_'+name,expects=('events',))
            self.to_chat()
        self.event_catalog=observed

    def task_list(self):
        opening = self.to_world()
        # World and City share the lower navigation bar. On City the top
        # control is the survivor routine timer, NOT the UTC clock. Verify
        # the UTC label before making any Task List tap.
        world_image = self.last_frame if self.last_frame is not None else self.tablet.screen()
        def utc_clock_visible(im):
            top = ocr_image(im, [round(im.width*.16), 0, round(im.width*.40), round(im.height*.052)], 6, scale=1.0)
            return "utc" in top.casefold()
        if not utc_clock_visible(world_image):
            # City -> World toggle in the bottom-right navigation button.
            # Do not guess beyond one verified toggle.
            opening.append(self.touch(.88, .95, "world", "world_toggle"))
            self.capture("task_world_map", expects=("world",))
            world_image = self.last_frame
            if not utc_clock_visible(world_image):
                raise ScreenMismatch("Task List requires World Map UTC clock; not visible after City→World toggle")
        # Top status bar UTC clock; never tap the City survivor timer.
        opening.append(self.touch(.285, .016, "task_list", "utc_clock"))
        self.capture("task_list", expects=("task_list",))
        self.routes["task_list.open"] = opening
        self.routes["task_list.return"] = self.to_chat()

    def mail(self):
        opening = self.to_world()
        opening.append(self.touch(.878, .817, "mail", "mail_button"))
        self.capture("mail_open", expects=("mail",))
        self.routes["mail.open"] = opening
        for label, xf in (("alliance", .33), ("system", .50)):
            # Mail category tabs occupy the top 6-12% of this portrait view.
            # The old y=.20 tapped the first message instead of the tab.
            self.touch(xf, .085, "mail", f"{label}_mail_tab")
            self.capture("mail_" + label, expects=("mail",))
            active = self.navigator.mail_category(self.last_frame)
            if active != label:
                raise ScreenMismatch(f"After mail_{label}: expected selected {label} tab, detected {active or 'unknown'}. Stopped safely.")
            # Save category overview: message titles need not be opened to be captured.
        self.routes["mail.return"] = self.to_chat()

    def run(self):
        started = datetime.now(timezone.utc).isoformat()
        failure = ""
        try:
            self.capture('starting_screen', expects=('world',))
            for feature in enabled_scans():
                execute_capture(self, feature.key)
            # Future-event lookup is read-only: nothing to register, send or claim.
            # Disabled by default: avoid excessive scanning when unavailable.
            if self.calibration.get("discover_event_tabs", False):
                self.events_catalog()
            self.to_world()
        except (ScreenMismatch, OSError, RuntimeError, ValueError) as exc:
            failure = str(exc)
        report = {
            "started_utc": started,
            "success": not bool(failure),
            "error": failure,
            "screen_size": list(self.size),
            "last_screen": self.current,
            "observations": self.observed,
            "verified_routes": self.routes,
            "writes_to_game": False,
            "elapsed_seconds": round(time.monotonic() - self._started_monotonic, 2),
            "fast_ocr_scale": 1.0,
            "readings": self.readings,
            "calendar_coverage": self.calendar_coverage,
            "event_catalog": self.event_catalog,
            "event_details_captured": self.details_captured,
            "event_detail_attempts": self.detail_attempts,
            "modules_checked": [f.key for f in enabled_scans()],
        }
        (self.destination / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
