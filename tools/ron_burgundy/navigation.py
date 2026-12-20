# tools/ron_burgundy/navigation.py
from __future__ import annotations

__version__ = "1.6.0"

import logging
import time
from typing import Callable

from screen_state import (recognize_fast, classify_screen, selected_mail_tab,
                          world_announcement_candidate, world_announcement_text,
                          quit_dialog_visual, WORLD_BUTTON_BOX, QUIT_CANCEL_BOX)
from healer import help_panel_visible

LOG = logging.getLogger(__name__)


class NavigationError(RuntimeError):
    """Raised when movement cannot be verified; never keep tapping blindly."""


class NavigationEngine:
    """Shared state verifier and bounded recovery for scheduled scans and surveys.

    State probes use pixels first, then a small OCR fallback only when needed.
    Any unknown screen requires a positive observation before more navigation.
    """

    def __init__(self, tablet, *, sleep: Callable[[float], None] = time.sleep,
                 read_text=None, clock_text=None, calibration=None, game_package: str = "com.gof.global",
                 help_hook=None):
        self.tablet = tablet
        # Optional callable(image) -> bool: handle an active World Map Help icon
        # whenever navigation sees the World Map (so Help is never missed mid-job).
        self.help_hook = help_hook
        self._in_help_hook = False
        self.sleep = sleep
        self.read_text = read_text
        self.clock_text = clock_text
        self.calibration = calibration or {}
        self.game_package = game_package
        self._last_launch = -1e9
        self._unknown_back_budget_used = 0
        # When the bounded unknown-screen Back budget runs out it is replenished
        # after this cool-down. Previously one stuck screen exhausted it for the
        # whole process lifetime and every later recovery failed immediately.
        self.budget_reset_seconds = 120.0
        self._budget_exhausted_at = None
        self._last_stuck_launch = -1e9

    def state(self, image=None, context: str = "") -> str:
        if image is None:
            image = self.tablet.screen()
        # The stable World Map footer remains visible underneath certain
        # fullscreen victory/occupation announcements. Recognising the footer
        # alone would falsely mark the obstructed screen as usable. OCR the
        # *small announcement region* only when a cheap colour prefilter shows
        # a large gold overlay; never OCR the World Map on every fast scan.
        if self.read_text is not None and world_announcement_candidate(image):
            w, h = image.size
            title = image.crop((round(w*.08), round(h*.25),
                                round(w*.92), round(h*.61)))
            if world_announcement_text(self.read_text(title)):
                return 'world_announcement'
        quick = recognize_fast(image, context=context)
        if quick == 'world' and self.help_hook is not None and not self._in_help_hook:
            self._in_help_hook = True
            try:
                handled = bool(self.help_hook(image))
            except Exception:  # never let Help handling break navigation
                LOG.exception('Help hook failed')
                handled = False
            finally:
                self._in_help_hook = False
            if handled:
                fresh = self.tablet.screen()
                return self.state(fresh, context=context)
        if quick:
            return quick
        # The game's own "Quit game?" box (Android Back on the City opens it).
        if quit_dialog_visual(image):
            return 'quit_dialog'
        # The Alliance Help page (blue body, yellow Auto-Help card) is a known,
        # safe-to-leave screen: one Android Back returns to the World Map.
        if help_panel_visible(image):
            return 'help_panel'
        # The OCR fallback is optional in pure navigation tests.
        if self.read_text is not None:
            return classify_screen(self.read_text(image), image)
        return "unknown"

    def mail_category(self, image=None) -> str | None:
        return selected_mail_tab(image or self.tablet.screen())

    def _unknown_back_allowed(self, unknown_backs: int) -> bool:
        """Bounded Back presses on an unidentified WoS screen, replenished over time."""
        now = time.monotonic()
        if self._unknown_back_budget_used >= 3:
            if self._budget_exhausted_at is None:
                self._budget_exhausted_at = now
            if now - self._budget_exhausted_at < self.budget_reset_seconds:
                return False
            self._unknown_back_budget_used = 0
            self._budget_exhausted_at = None
        return unknown_backs < 2

    def _stuck_nudge(self) -> None:
        """After the Back budget is spent, bring the installed WoS app forward again.

        Throttled to once per five minutes. It never force-stops anything and
        never taps an unidentified screen; it only asks Android to foreground
        the same official package that the normal recovery already launches.
        """
        now = time.monotonic()
        if now - self._last_stuck_launch < 300:
            return
        self._last_stuck_launch = now
        LOG.warning('Screen still unrecognised after bounded Back recovery; re-foregrounding WoS')
        self._launch_game()

    def _leave_help_panel(self, image) -> bool:
        """Back out of the verified Alliance Help page; confirm the screen changed."""
        if self.state(image) != 'help_panel':
            return False
        self.tablet.back()
        self.sleep(.45)
        after = self.state(self.tablet.screen())
        if after == 'help_panel':
            LOG.warning('Help page did not close after Back; stopping')
            return False
        self._unknown_back_budget_used = 0
        self._budget_exhausted_at = None
        return True

    def reopen_help_panel(self) -> bool:
        """Open the Help page from the World Map using TAUGHT buttons only.

        Needs 'alliance_button' and 'alliance_help_button' in the saved
        calibration; never guesses coordinates. Verifies the Help page appeared;
        otherwise returns to the World Map and reports failure.
        """
        buttons = self.calibration.get('buttons', {})
        if 'alliance_button' not in buttons or 'alliance_help_button' not in buttons:
            return False
        image = self.tablet.screen()
        if help_panel_visible(image):
            return True
        if self.state(image) != 'world':
            return False
        self._tap_calibrated('alliance_button', image, (0, 0))
        self.sleep(1.2)
        menu = self.tablet.screen()
        self._tap_calibrated('alliance_help_button', menu, (0, 0))
        self.sleep(1.2)
        if help_panel_visible(self.tablet.screen()):
            return True
        LOG.warning('Help page did not open from the taught Alliance buttons')
        self.recover_world(max_actions=4)
        return False

    def _tap_box(self, image, box) -> None:
        """Tap a random spot inside a fractional box, never the same pixel twice."""
        import random
        (x0, x1), (y0, y1) = box
        self.tablet.tap(round(image.width * random.uniform(x0, x1)),
                        round(image.height * random.uniform(y0, y1)))

    def _close_quit_dialog(self, image) -> bool:
        """Tap Cancel on the verified "Quit game?" box (Back does not close it)."""
        if self.state(image) != 'quit_dialog':
            return False
        self._tap_box(image, QUIT_CANCEL_BOX)
        self.sleep(.8)
        if self.state(self.tablet.screen()) == 'quit_dialog':
            LOG.warning('Quit game? box did not close after Cancel; stopping')
            return False
        self._unknown_back_budget_used = 0
        return True

    def _city_to_world(self, image) -> bool:
        """From the verified City, tap the World button and confirm the screen changed."""
        if self.state(image) != 'city':
            return False
        if 'world_toggle' in self.calibration.get('buttons', {}):
            # The taught "City → World Map" button, if one was saved.
            self._tap_calibrated('world_toggle', image, (0, 0))
        else:
            self._tap_box(image, WORLD_BUTTON_BOX)
        self.sleep(2.0)
        if self.state(self.tablet.screen()) == 'city':
            LOG.warning('Still on the City after tapping World; stopping')
            return False
        self._unknown_back_budget_used = 0
        return True

    def _tap_calibrated(self, name, image, fallback):
        from calibration import button_point
        config = {"calibration": self.calibration}
        if name in self.calibration.get("buttons", {}):
            self.tablet.tap(*button_point(config, name, image.size))
        else:
            self.tablet.tap(*fallback)

    def _close_alliance_notice(self, frame) -> bool:
        """Dismiss a *verified* Alliance Notice; Back alone may leave its modal open.

        Prefer the existing taught Alliance Notice -> Chat control.  The
        fallback targets only the X in the known portrait notice header, and
        only when screen classification has positively identified the notice.
        A failed verification stops further tapping on that view.
        """
        if self.state(frame) != 'alliance_notice':
            return False
        from calibration import button_center
        learned = self.calibration.get('buttons', {}).get('alliance_chat')
        if learned is not None:
            try:
                xy = button_center({'calibration': self.calibration},
                                   'alliance_chat', frame.size)
            except (ValueError, KeyError, TypeError):
                LOG.warning('Saved Alliance Notice close button is invalid')
                return False
        elif frame.height >= frame.width * 1.3:
            # The verified WoS Alliance Notice popup has an X at the upper-
            # right corner of its purple header; never use this on unknown UI.
            xy = [round(frame.width * .925), round(frame.height * .251)]
        else:
            LOG.warning('Alliance Notice is not in the supported portrait view')
            return False
        self.tablet.tap(*xy)
        self.sleep(.6)
        after = self.state(self.tablet.screen())
        if after == 'alliance_notice':
            LOG.warning('Alliance Notice close did not change the screen; stopping')
            return False
        self._unknown_back_budget_used = 0
        return after != 'unknown'

    def _dismiss_world_announcement(self, image) -> bool:
        """Close only an OCR-confirmed noninteractive World Map announcement.

        Use one Android Back; verify the banner is gone before continuing.
        A screenshot without the expected World Map remains untrusted.
        """
        if self.state(image) != 'world_announcement':
            return False
        self.tablet.back()
        self.sleep(.35)
        after = self.state(self.tablet.screen())
        if after == 'world':
            self._unknown_back_budget_used = 0
            LOG.info('World announcement dismissed; unobstructed World Map verified')
            return True
        LOG.warning('World announcement dismissal not verified; current=%s', after)
        return False

    def recover_world(self, *, max_actions: int = 5) -> bool:
        """Return to the World Map, with bounded verified navigation only.

        Accept the WoS-specific map state verified by its screenshot signature.
        Never substitute fallible OCR of the UTC clock for that signature, tap
        outside the game, or repeat unknown Back indefinitely.
        """
        max_actions = min(8, max(0, int(max_actions)))
        unknown_backs = 0
        for _ in range(max_actions):
            frame = self.tablet.screen()
            seen = self.state(frame)
            foreground_fn = getattr(self.tablet, 'foreground_package', None)
            foreground = foreground_fn() if callable(foreground_fn) else None
            if not isinstance(foreground, str):
                foreground = None
            if foreground and foreground != self.game_package:
                self._launch_game()
                return False
            if seen == 'world':
                # The WoS-specific footer has ALREADY been identified by the
                # screen recogniser.  Reading the small UTC clock is a separate,
                # fallible OCR operation, not a safe reason to switch screens.
                # Previously a single missed 'UTC' sent us from the correct
                # World Map into City, stranding Task List and other checks.
                self._unknown_back_budget_used = 0
                self._world_toggle_attempted = False
                return True
            if seen == 'unknown' and foreground is None:
                self._launch_game()
                return False
            if seen == 'unknown':
                if time.monotonic() - self._last_launch < 30:
                    return False
                if not self._unknown_back_allowed(unknown_backs):
                    LOG.warning('Unknown game screen: Back budget exhausted')
                    self._stuck_nudge()
                    return False
                self.tablet.back()
                unknown_backs += 1
                self._unknown_back_budget_used += 1
            elif seen == 'help_panel':
                if not self._leave_help_panel(frame):
                    return False
                continue
            elif seen == 'world_announcement':
                # Back only on a verified game announcement, never a generic
                # gold UI (which might contain a claim/purchase control).
                if not self._dismiss_world_announcement(frame):
                    return False
                continue
            elif seen == 'alliance_notice':
                self._unknown_back_budget_used = 0
                if not self._close_alliance_notice(frame):
                    return False
                continue
            elif seen == 'quit_dialog':
                if not self._close_quit_dialog(frame):
                    return False
                continue
            elif seen == 'city':
                if not self._city_to_world(frame):
                    return False
                continue
            elif seen in ('chat', 'calendar', 'events', 'mail', 'mail_detail',
                          'task_list'):
                self._unknown_back_budget_used = 0
                self.tablet.back()
            else:
                LOG.warning('Unrecognised screen %s; no blind actions', seen)
                return False
            self.sleep(.55)
        verified = self.tablet.screen()
        return self.state(verified) == 'world'

    def recover_chat(self, *, max_actions: int = 5) -> bool:
        """Bounded, verified recovery to Alliance Chat without blind external-app taps.

        If WoS is in the background, bring only its *installed official package*
        to the foreground. Wait for loading before attempting in-game actions.
        Inside WoS, first use observed known screens; unknown WoS views get at
        most two Back presses followed by verification. No purchases, claims,
        Send presses, force-stop, or activity outside the WoS package.
        """
        max_actions = min(8, max(0, int(max_actions)))
        unknown_backs = 0
        last_state = None
        for _ in range(max_actions):
            image = self.tablet.screen()
            state = self.state(image)
            foreground_fn = getattr(self.tablet, 'foreground_package', None)
            foreground = foreground_fn() if callable(foreground_fn) else None
            if not isinstance(foreground, str):
                foreground = None
            if state == 'chat' and (foreground is None or foreground == self.game_package):
                self._unknown_back_budget_used = 0
                return True
            if state == 'unknown' and foreground is None:
                # Dumpsys may not expose a focused app after a crash; launching
                # the installed game is safer than touching an unidentified UI.
                self._launch_game()
                return False
            if foreground and foreground != self.game_package:
                # Never press Back or tap through Android launcher, system dialogs
                # or other apps. Only start the explicitly selected game package.
                if not self._launch_game():
                    return False
                return False  # allow game startup; next monitor tick verifies chat
            if state != 'unknown':
                self._unknown_back_budget_used = 0
            if state == 'world':
                # World has already been verified visually; an OCR miss in the
                # tiny clock must not cause an unrelated City/World toggle.
                self._tap_calibrated('chat_preview', image,
                                     (round(image.width * .34), round(image.height * .885)))
            elif state == 'help_panel':
                if not self._leave_help_panel(image):
                    return False
                continue
            elif state == 'world_announcement':
                if not self._dismiss_world_announcement(image):
                    return False
                continue
            elif state == 'alliance_notice':
                if not self._close_alliance_notice(image):
                    return False
                continue
            elif state == 'quit_dialog':
                if not self._close_quit_dialog(image):
                    return False
                continue
            elif state == 'city':
                if not self._city_to_world(image):
                    return False
                continue
            elif state in ('calendar', 'events', 'task_list', 'mail',
                           'mail_detail'):
                self.tablet.back()
            elif state == 'unknown':
                # An unknown screenshot may be a splash screen, login, loading,
                # battle or Android screen. Only use Back after *confirming* WoS
                # is the foreground app and the launch grace period has elapsed.
                if foreground != self.game_package:
                    LOG.warning('Unknown foreground: refusing navigation')
                    return False
                if time.monotonic() - self._last_launch < 30:
                    LOG.info('Waiting for WoS to finish starting')
                    return False
                if not self._unknown_back_allowed(unknown_backs):
                    LOG.error('WoS unknown screen remained after bounded Back recovery')
                    self._stuck_nudge()
                    return False
                self.tablet.back()
                unknown_backs += 1
                self._unknown_back_budget_used += 1
            else:
                LOG.warning('Unexpected screen %s; not navigating blindly', state)
                return False
            self.sleep(.55)
            observed = self.state()
            if observed == 'chat':
                return True
            if observed == state and last_state == state:
                LOG.warning('Recovery made no progress on %s', state)
                return False
            last_state = state
        return self.state() == 'chat'

    def _launch_game(self) -> bool:
        """Start the installed WoS package only, throttled across monitor ticks."""
        now = time.monotonic()
        if now - self._last_launch < 90:
            return False
        launcher = getattr(self.tablet, 'launch_game', None)
        if not callable(launcher):
            return False
        if not launcher(self.game_package):
            LOG.warning('WoS package %s was not launched', self.game_package)
            return False
        self._last_launch = now
        LOG.info('Launched WoS from Android foreground; verifying chat after load')
        return True

    def require(self, expected: str, *, image=None) -> None:
        seen = self.state(image)
        if seen != expected:
            raise NavigationError(f"Expected {expected}; observed {seen}")
