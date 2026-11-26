"""Developer self-tests, reachable only when Parrot was started with PARROT_DEBUG=1.

A second `parrot` process can hand the running one a small JSON message (see `STATUS.md`, "Live testing"):
report state, press the real shortcut, run a transcript through the real pipeline without a microphone, type
a test text, read the focused field. Nothing here runs in a normal start, and these lines may contain the
user's words, which is why a debug log must never be attached to a public problem report.
"""

from __future__ import annotations

import logging
import sys
import threading
import time

log = logging.getLogger(__name__)


def run(app, msg: dict) -> None:
    """Carry out one debug message on the running application (`app` is the `ParrotApp`)."""
    cmd = msg.get("cmd")
    ctrl, plat = app.controller, app.platform
    if cmd == "diag":
        fg = plat.foreground()
        log.info("diag: enabled=%s can_stt=%s hotkey_errors=%s permissions=%s rec=%s front=%s/%r parrot(visible=%s "
                 "in_nest=%s mode=%s) notch=%s", ctrl.enabled, ctrl.router.can("stt"), ctrl.hotkey_errors,
                 plat.permissions(), ctrl.rec, fg.key, fg.title[:40],
                 app.parrot.isVisible() if app.parrot else None,
                 app.parrot.life.in_nest if app.parrot else None, app.parrot.mode if app.parrot else None,
                 (app.notch.phase, round(app.notch.out, 2)) if app.notch else None)
        role = sub = None
        if sys.platform == "darwin":
            import ApplicationServices as AS

            from parrot.backend.platform.macos import ax
            el = ax.focused_element(fg.pid)
            role, sub = ax.role(el) if el is not None else None, ax.attr(el, AS.kAXSubroleAttribute)
        log.info("diag field: %s (role=%s subrole=%s) app=%s bundle=%s known=%s cats=%s", plat.field_kind(fg), role,
                 sub, fg.process, fg.bundle_id, fg.known, sorted(fg.categories))
        if app.parrot is not None:
            b, lf = app.parrot, app.parrot.life
            log.info("diag parrot: pos=(%d,%d) flown=%s hover=%s target=%s going_home=%s foraging=%s nest_mode=%s "
                     "scale=%.2f since_mode=%.1fs since_activity=%.1fs opacity=%.2f", b.x(), b.y(), b.flown,
                     b.hover, (b.flight_target.x(), b.flight_target.y()) if b.flight_target else None,
                     lf.going_home, lf.foraging, lf.nest_mode, lf.scale(), time.time() - b.mode_since,
                     time.time() - b._last_activity, b.windowOpacity())
            log.info("diag life: activity=%s seeds=%d bug=%s carrying=%s pending=%s peck=%s pose=%s idle=%.1fs",
                     lf.activity, len(lf.seeds), (round(lf.bug.x), lf.bug.caught) if lf.bug else None, lf.carrying,
                     lf._pending is not None, lf._peck is not None,
                     getattr(b.bird, "pose_now", None) if b.bird else None, lf.idle_seconds())
    elif cmd == "hotkey" and sys.platform == "darwin":
        from parrot.backend.platform.hotkeys import parse_combo
        from parrot.backend.platform.macos import input as mi
        from parrot.backend.platform.macos.hotkeys import KEYCODES
        mods, key = parse_combo(ctrl.hotkey_combo(msg.get("name") or "dictate"))
        mi.kVK.setdefault(key, KEYCODES[key])
        flags = 0
        for m in mods:
            flags |= {"cmd": mi.CMD, "shift": mi.SHIFT, "alt": mi.ALT, "ctrl": mi.CTRL}[m]
        log.info("debug: posting %s+%s -> %s", "+".join(mods), key, mi.send_key(key, flags))
    elif cmd == "key" and sys.platform == "darwin":       # e.g. {"cmd":"key","key":"l","mods":["cmd"]}
        from parrot.backend.platform.macos import input as mi
        from parrot.backend.platform.macos.hotkeys import KEYCODES
        key = str(msg.get("key"))
        mi.kVK.setdefault(key, KEYCODES[key])
        flags = 0
        for m in msg.get("mods") or []:
            flags |= {"cmd": mi.CMD, "shift": mi.SHIFT, "alt": mi.ALT, "ctrl": mi.CTRL}[m]
        mi.send_key(key, flags)
    elif cmd == "say":                                   # read a sentence aloud with the current voice
        eng = "cloud" if (app.settings.get("voice_engine") == "cloud" and ctrl.router.can("tts")) else "system"
        log.info("debug say: engine=%s route=%s", eng, ctrl.router.describe("tts") if eng == "cloud" else "-")
        ctrl.speaker().preview(None, eng, str(msg.get("text") or "Hi! I'm Parrot. This is how I sound."))
    elif cmd == "dictate":                               # run a transcript through the real pipeline (no mic)
        def run(text=str(msg.get("text") or ""), mode=str(msg.get("mode") or "dictate"),
                want=str(msg.get("app") or "")):
            import numpy as np
            front = plat.foreground().key
            if not want or front != want:               # never type into whatever happens to be in front
                log.warning("debug dictate skipped: front app is %s, expected %s", front, want or "(not given)")
                return
            t = np.arange(16000) / 16000.0
            loud = (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16)
            orig = ctrl._transcript
            ctrl._transcript = lambda samples, live: (text, 1)
            ctrl.target = plat.foreground()
            ctrl._locate_caret()
            try:
                ctrl._process_inner(loud, mode, ctrl.target, None, time.perf_counter())
            except Exception:
                log.exception("debug dictate failed")
            finally:
                ctrl._transcript = orig
        threading.Thread(target=run, daemon=True).start()
    elif cmd in ("quick", "paste_last"):                 # a quick action on the selection / paste last
        want, front = str(msg.get("app") or ""), plat.foreground().key
        if not want or front != want:
            log.warning("debug %s skipped: front app is %s, expected %s", cmd, front, want or "(not given)")
        elif cmd == "quick":
            ctrl.quick_action(str(msg.get("id") or ""))
        else:
            ctrl.paste_last()
    elif cmd == "read":                                  # what is in the focused text field now
        fg = plat.foreground()
        log.info("debug read: app=%s text=%r", fg.key, (plat.focused_text(fg) or "")[-int(msg.get("n") or 300):])
    elif cmd == "capture":                               # can Parrot capture the front window?
        fg = plat.foreground()
        img = plat.capture_window(fg)
        log.info("debug capture: app=%s window=%s permission=%s -> %s", fg.key, fg.window,
                 plat.permissions().get("screen"), img.size if img is not None else None)
    elif cmd == "ask":                                   # a typed command, as if spoken
        threading.Thread(target=lambda: ctrl._run_command(str(msg.get("text") or ""), None, plat.foreground(),
                                                          1.0, time.perf_counter()), daemon=True).start()
    elif cmd == "forage" and app.parrot is not None:
        lf = app.parrot.life
        lf._last_activity = "bug" if msg.get("what", "seeds") == "seeds" else "seeds"
        lf._last_forage = -1e9
        lf._demo_until = time.time() + 60               # keep going while the developer watches
        lf._start_forage(time.time())
        log.info("debug: forage %s started; seeds=%d bug=%s", lf.activity, len(lf.seeds), lf.bug is not None)
    elif cmd == "type":
        def work():
            fg = plat.foreground()
            if sys.platform == "darwin":
                import ApplicationServices as AS

                from parrot.backend.platform.macos import ax
                el = ax.focused_element(fg.pid)
                rng = ax.attr(el, AS.kAXSelectedTextRangeAttribute)
                try:
                    got = AS.AXValueGetValue(rng, AS.kAXValueCFRangeType, None)
                except Exception as e:
                    got = repr(e)
                log.info("debug caret: role=%s range=%r decoded=%r before=%r", ax.role(el), rng, got,
                         ax.char_before_caret(el))
            before = plat.focused_text(fg)
            res = plat.insert_text(str(msg.get("text") or "Parrot typing test"), ctx=fg)
            time.sleep(0.5)
            after = plat.focused_text(fg)
            log.info("debug type: app=%s result=%s field before=%r after=%r", fg.key, res,
                     (before or "")[-40:], (after or "")[-60:])
        threading.Thread(target=work, daemon=True).start()
