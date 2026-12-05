"""macOS backend."""

from __future__ import annotations

import logging
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from parrot import APP_ID
from parrot.apps import AppContext
from parrot.backend.platform.base import CaretInfo, Platform
from parrot.backend.platform.macos import ax

log = logging.getLogger(__name__)

LAUNCH_AGENT = Path.home() / "Library" / "LaunchAgents" / f"{APP_ID}.plist"
_OLD_LAUNCH_AGENT = LAUNCH_AGENT.with_name("com.parrot.voice.plist")     # the ID builds had before 5 Dec 2026
_PRIVACY_URLS = {
    "microphone": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "automation": "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
}

# NSWindow levels / behaviours
NS_FLOATING_LEVEL = 3
NS_STATUS_LEVEL = 25
NS_POPUP_LEVEL = 101
CB_ALL_SPACES, CB_STATIONARY, CB_IGNORES_CYCLE, CB_FULLSCREEN_AUX = 1 << 0, 1 << 4, 1 << 6, 1 << 8
STYLE_NONACTIVATING_PANEL = 1 << 7


def sees_window_titles() -> bool:
    """A live check for Screen Recording: another app's window titles can only be read with the permission.
    CGPreflightScreenCaptureAccess keeps answering what was true when Parrot started, so right after the user
    turns the permission on it still says no."""
    try:
        import Quartz
        me = os.getpid()
        opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
            if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowOwnerPID") != me and w.get("kCGWindowName"):
                return True
    except Exception:
        log.debug("window title check failed", exc_info=True)
    return False


def mail_handler() -> tuple:
    """(path, bundle id, is it running) of the app that opens email links. Main thread only (AppKit)."""
    import AppKit
    from Foundation import NSURL
    url = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("mailto:a@example.com"))
    if url is None:
        return "", "", False
    bundle = AppKit.NSBundle.bundleWithURL_(url)
    bid = str(bundle.bundleIdentifier() or "") if bundle is not None else ""
    running = bool(bid and AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bid))
    return str(url.path()), bid, running


def finished_launching(bundle_id: str) -> bool:
    import AppKit
    apps = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle_id) or []
    return any(a.isFinishedLaunching() for a in apps)


class MacPlatform(Platform):
    name = "macos"
    paste_hint = "⌘V"

    def __init__(self):
        self._hotkeys = None

    def hotkeys(self):
        if self._hotkeys is None:
            from parrot.backend.platform.macos.hotkeys import MacHotkeys
            self._hotkeys = MacHotkeys()
        return self._hotkeys

    def start(self):
        """Keep the frontmost-app cache fresh from the main thread (NSWorkspace is main-thread only)."""
        from PySide6.QtCore import QTimer

        from parrot.backend.platform.macos.input import refresh_front
        from parrot.qtutil import call_on_main

        def install():
            refresh_front()
            self._front_timer = QTimer()
            self._front_timer.setInterval(250)
            self._front_timer.timeout.connect(refresh_front)
            self._front_timer.start()
        try:
            call_on_main(install, wait=True)
        except Exception:
            log.exception("front-app tracking failed to start")

    def stop(self):
        if self._hotkeys is not None:
            self._hotkeys.stop()

    # ---- context
    def foreground(self) -> AppContext:
        from parrot.backend.platform.macos.input import foreground_app
        try:
            return foreground_app()
        except Exception:
            log.exception("foreground app lookup failed")
            return AppContext()

    def is_fullscreen(self, ctx: AppContext) -> bool:
        """Does the app's window cover a whole display? Uses CoreGraphics (safe on any thread; NSScreen is not)."""
        b = (ctx.extra or {}).get("bounds")
        if not b or "remote" in ctx.categories:
            return False
        try:
            import Quartz
            err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
            for d in (ids or [])[:count]:
                r = Quartz.CGDisplayBounds(d)
                if b[2] >= r.size.width and b[3] >= r.size.height:
                    return True
        except Exception:
            log.debug("could not read the display list", exc_info=True)
        return False

    def caret_position(self, timeout: float = 0.15) -> CaretInfo | None:
        if not ax.trusted():
            return None
        try:
            from parrot.backend.platform.macos.input import foreground_app
            pid = foreground_app().pid
            el = ax.focused_element(pid)
            r = ax.caret_rect(el) if el is not None else None
            if r and 0 < r[3] < 400:
                return CaretInfo(int(r[0]), int(r[1]), int(r[2]), int(r[3]), "ax", True)
            f = ax.element_frame(el) if el is not None else None
            if f and f[2] > 0 and f[3] > 0:
                return CaretInfo(int(f[0]), int(f[1]), 0, int(min(f[3], 48)), "focus", False)
        except Exception:
            log.debug("caret lookup failed", exc_info=True)
        return None

    def user_full_name(self) -> str:
        try:
            import Foundation
            return str(Foundation.NSFullUserName() or "")
        except Exception:
            return ""

    # ---- text
    def insert_text(self, text, restore=True, verify=True, ctx=None):
        from parrot.backend.platform.macos.input import insert_text
        return insert_text(text, restore=restore, verify=verify, ctx=ctx)

    def get_selected_text(self) -> str:
        from parrot.backend.platform.macos.input import foreground_app, get_selected_text
        return get_selected_text(foreground_app().pid)


    def get_clipboard(self):
        from parrot.backend.platform.macos.input import get_clipboard_text
        return get_clipboard_text()

    def set_clipboard(self, text, html=None):
        from parrot.backend.platform.macos.input import set_clipboard_text
        return set_clipboard_text(text, html)

    def extend_selection(self, chars: int) -> bool:
        from parrot.backend.platform.macos.input import SHIFT, send_key_repeat, wait_for_hands_off
        if not ax.trusted() or not chars:
            return False
        wait_for_hands_off()
        return send_key_repeat("left" if chars > 0 else "right", SHIFT, abs(chars))

    def collapse_selection(self) -> bool:
        from parrot.backend.platform.macos.input import send_key
        return ax.trusted() and send_key("right")

    def select_last_insert(self, text, ctx=None) -> bool:
        # Accessibility can select the exact range with no key presses; apps that don't allow it get the keys.
        if ax.trusted():
            try:
                if ax.select_before_caret(ax.focused_element(ctx.pid if ctx else None), text):
                    return True
            except Exception:
                log.debug("select through Accessibility failed", exc_info=True)
        return super().select_last_insert(text, ctx)

    def send_key_action(self, action: str) -> bool:
        from parrot.backend.platform.macos.input import KEY_ACTIONS, send_key, wait_for_hands_off
        spec = KEY_ACTIONS.get(action)
        if not spec or not ax.trusted():
            return False
        wait_for_hands_off()
        return send_key(*spec)

    def type_text(self, text: str) -> bool:
        from parrot.backend.platform.macos.input import type_unicode
        return ax.trusted() and type_unicode(text)

    def paste_plain(self, text: str) -> bool:
        from parrot.backend.platform.macos.input import paste_plain
        return paste_plain(text)

    def wait_for_hands_off(self, timeout=3.0):
        from parrot.backend.platform.macos.input import wait_for_hands_off
        return wait_for_hands_off(timeout)

    def focused_text(self, ctx=None):
        if not ax.trusted():
            return None
        try:
            return ax.value(ax.focused_element(ctx.pid if ctx else None))
        except Exception:
            return None

    def context_text(self, ctx, max_chars=6000):
        if not ax.trusted() or not ctx.pid:
            return ""
        try:
            from parrot.backend.platform.macos.automation import window_text
            return window_text(ctx.pid, max_chars)
        except Exception:
            log.debug("context text failed", exc_info=True)
            return ""

    def open_url(self, url: str) -> bool:
        if url.lower().startswith("mailto:"):
            self._start_mail_app_first()
        return super().open_url(url)

    def _start_mail_app_first(self, wait_s: float = 8.0) -> None:
        """A mail app that isn't running opens its main window after the draft and covers it. Start the app
        (in the background) and let its window appear first, so the draft opens on top."""
        from parrot.qtutil import call_on_main, is_main_thread
        if is_main_thread():
            return                                           # never hold the UI for this
        try:
            path, bundle_id, running = call_on_main(mail_handler, wait=True, timeout=3.0)
            if running or not path:
                return
            subprocess.run(["/usr/bin/open", "-g", path], check=False, timeout=10)
            deadline = time.time() + wait_s
            while time.time() < deadline:
                time.sleep(0.25)
                if call_on_main(lambda: finished_launching(bundle_id), wait=True, timeout=3.0):
                    break
            time.sleep(1.0)                                  # its window appears just after it reports ready
        except Exception:
            log.debug("could not start the mail app first", exc_info=True)

    def open_url_in(self, app: str, url: str) -> bool:
        from parrot.backend.platform.macos.automation import find_app
        path = find_app(app)
        if not path:
            return False
        subprocess.Popen(["/usr/bin/open", "-a", path, url])
        return True

    def open_app(self, name: str) -> bool:
        from parrot.backend.platform.macos.automation import find_app
        path = find_app(name)
        if not path:
            return False
        subprocess.Popen(["/usr/bin/open", path])
        return True

    # ---- integrations
    def capture_window(self, ctx, max_side=1600):
        from parrot.backend.platform.macos.automation import capture_window
        return capture_window(ctx.window, max_side)

    def mention_picker(self, ctx):
        if not ax.trusted() or not ctx.pid:
            return None
        from parrot.backend.platform.macos.automation import AxPicker
        p = AxPicker(ctx.pid)
        return p if p.available else None

    def excel(self):
        from parrot.backend.platform.macos.automation import ExcelScript
        return ExcelScript()

    # ---- voice
    def system_voices(self):
        from parrot.backend.platform.macos.speech import list_voices
        return list_voices()

    def synthesize(self, text, voice_id=None, rate=1.0):
        from parrot.backend.platform.macos.speech import synthesize
        return synthesize(text, voice_id, rate)

    # ---- system
    def set_autostart(self, enabled: bool) -> None:
        _OLD_LAUNCH_AGENT.unlink(missing_ok=True)        # or an earlier build's entry would start Parrot twice
        if enabled:
            if getattr(sys, "frozen", False):
                exe = Path(sys.executable)
                app = next((p for p in exe.parents if p.suffix == ".app"), None)
                args = ["/usr/bin/open", "-a", str(app), "--args", "--background"] if app else [str(exe), "--background"]
            else:
                args = [sys.executable, "-m", "parrot", "--background"]
            LAUNCH_AGENT.parent.mkdir(parents=True, exist_ok=True)
            LAUNCH_AGENT.write_bytes(plistlib.dumps({
                "Label": APP_ID, "ProgramArguments": args, "RunAtLoad": True,
                "ProcessType": "Interactive"}))
        else:
            try:
                LAUNCH_AGENT.unlink()
            except FileNotFoundError:
                pass

    def permissions(self) -> dict:
        out = {"accessibility": "granted" if ax.trusted() else "denied", "automation": "unknown"}
        try:
            import AVFoundation
            st = AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio)
            out["microphone"] = {3: "granted", 2: "denied", 1: "denied"}.get(int(st), "unknown")
        except Exception:
            out["microphone"] = "unknown"
        try:
            import Quartz
            out["screen"] = "granted" if (Quartz.CGPreflightScreenCaptureAccess() or sees_window_titles()) \
                else "denied"
        except Exception:
            out["screen"] = "unknown"
        return out

    def request_permission(self, name: str) -> None:
        try:
            if name == "accessibility":
                ax.trusted(prompt=True)
            elif name == "microphone":
                import AVFoundation
                AVFoundation.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
                    AVFoundation.AVMediaTypeAudio, lambda granted: None)
            elif name == "screen":
                import Quartz
                Quartz.CGRequestScreenCaptureAccess()
            elif name == "automation":
                from parrot.backend.platform.macos.automation import osascript
                osascript('tell application "System Events" to return name of first process')
        except Exception:
            log.exception("permission request failed (%s)", name)

    def open_permission_settings(self, name: str) -> None:
        url = _PRIVACY_URLS.get(name)
        if url:
            subprocess.Popen(["/usr/bin/open", url])

    def reveal_file(self, path) -> None:
        subprocess.Popen(["/usr/bin/open", "-R", str(path)])

    def mouse_presses(self) -> int | None:
        try:
            import Quartz
            state = Quartz.kCGEventSourceStateCombinedSessionState
            return sum(int(Quartz.CGEventSourceCounterForEventType(state, kind)) for kind in (
                Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown, Quartz.kCGEventOtherMouseDown))
        except Exception:
            return None

    def mouse_down_anywhere(self) -> bool:
        try:
            import AppKit
            return bool(AppKit.NSEvent.pressedMouseButtons())
        except Exception:
            return False

    # ---- windows
    @staticmethod
    def _nswindow(widget):
        import objc
        view = objc.objc_object(c_void_p=int(widget.winId()))
        return view.window()

    def make_floating(self, widget, interactive=True, level="floating"):
        """Never activate Parrot, stay on every Space and over full-screen apps, don't hide on deactivate."""
        try:
            win = self._nswindow(widget)
            if win is None:
                return
            win.setLevel_({"floating": NS_FLOATING_LEVEL + 1, "status": NS_STATUS_LEVEL + 2,
                           "popup": NS_POPUP_LEVEL}.get(level, NS_FLOATING_LEVEL + 1))
            win.setCollectionBehavior_(CB_ALL_SPACES | CB_STATIONARY | CB_IGNORES_CYCLE | CB_FULLSCREEN_AUX)
            win.setHidesOnDeactivate_(False)
            if hasattr(win, "setBecomesKeyOnlyIfNeeded_"):
                win.setStyleMask_(win.styleMask() | STYLE_NONACTIVATING_PANEL)
                win.setBecomesKeyOnlyIfNeeded_(True)
                win.setFloatingPanel_(True)
            win.setIgnoresMouseEvents_(not interactive)
            win.setHasShadow_(False)
            win.setLevel_({"floating": NS_FLOATING_LEVEL + 1, "status": NS_STATUS_LEVEL + 2,
                           "popup": NS_POPUP_LEVEL}.get(level, NS_FLOATING_LEVEL + 1))
            if hasattr(win, "setAnimationBehavior_"):
                win.setAnimationBehavior_(2)          # NSWindowAnimationBehaviorNone: we animate ourselves
        except Exception:
            log.exception("make_floating failed")

    def field_kind(self, ctx=None) -> str | None:
        if not ax.trusted():
            return None
        try:
            import ApplicationServices as AS
            if ctx is not None and ctx.pid and "browser" in ctx.categories:
                ax.enable_web_content(ctx.pid)
            el = ax.focused_element(ctx.pid if ctx else None)
            if el is None:
                return None
            role = ax.role(el)
            sub = str(ax.attr(el, AS.kAXSubroleAttribute) or "")
            if role in ("AXTextField", "AXSearchField", "AXComboBox") or sub == "AXSearchField":
                return "single"
            if role == "AXTextArea":
                return "multi"
        except Exception:
            log.debug("field_kind failed", exc_info=True)
        return None

    def display_asleep(self) -> bool:
        try:
            import Quartz
            return bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID()))
        except Exception:
            return False

    def idle_seconds(self) -> float | None:
        try:
            import Quartz
            return float(Quartz.CGEventSourceSecondsSinceLastEventType(
                Quartz.kCGEventSourceStateCombinedSessionState, Quartz.kCGAnyInputEventType))
        except Exception:
            return None

    def set_click_through(self, widget, on: bool) -> None:
        try:
            win = self._nswindow(widget)
            if win is not None and bool(win.ignoresMouseEvents()) != bool(on):
                win.setIgnoresMouseEvents_(bool(on))
        except Exception:
            log.exception("set_click_through failed")

    def set_frame_unconstrained(self, widget, x: float, y: float, w: float, h: float) -> None:
        """Place a window anywhere, including over the menu bar (the notch island); Qt-logical coordinates."""
        try:
            import AppKit
            win = self._nswindow(widget)
            # macOS keeps ordinary windows out of the menu bar; a level above it lifts that restriction.
            win.setLevel_(max(int(win.level()), NS_STATUS_LEVEL + 2))
            primary_h = AppKit.NSScreen.screens()[0].frame().size.height
            win.setFrame_display_(AppKit.NSMakeRect(x, primary_h - y - h, w, h), True)
        except Exception:
            log.exception("set_frame failed")

    def notch(self, screen=None):
        """The camera notch of the built-in display as Qt-logical (x, y, w, h), or None."""
        try:
            import AppKit
            screens = AppKit.NSScreen.screens()
            primary_h = screens[0].frame().size.height
            for s in screens:
                if not hasattr(s, "auxiliaryTopLeftArea"):
                    return None
                inset = s.safeAreaInsets().top
                if inset <= 0:
                    continue
                left, right = s.auxiliaryTopLeftArea(), s.auxiliaryTopRightArea()
                f = s.frame()
                # the gap between the two unobscured top corners is the notch (same coordinate space for both,
                # whether or not this screen is the main one)
                x = f.origin.x + (left.origin.x - f.origin.x if left.origin.x >= f.origin.x else left.origin.x) \
                    + left.size.width
                w = (right.origin.x - left.origin.x) - left.size.width
                if w <= 0:
                    continue
                top = primary_h - (f.origin.y + f.size.height)
                return float(x), float(top), float(w), float(inset)
        except Exception:
            log.debug("notch lookup failed", exc_info=True)
        return None

    def set_dock_visible(self, visible: bool) -> None:
        """Show Parrot in the Dock / ⌘Tab only while its main window is open."""
        try:
            import AppKit
            app = AppKit.NSApplication.sharedApplication()
            app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular if visible
                                     else AppKit.NSApplicationActivationPolicyAccessory)
            if visible:
                app.activateIgnoringOtherApps_(True)
        except Exception:
            log.debug("activation policy change failed", exc_info=True)
