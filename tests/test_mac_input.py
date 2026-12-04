"""macOS typing details that broke in real use."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS input")


def test_leading_space_after_existing_text():
    from parrot.backend.platform.macos.input import with_leading_space as w
    assert w("The report.", ".") == " The report."          # "...Third line.|" -> no glued "line.The"
    assert w("the report", "d") == " the report"
    assert w("The report.", " ") == "The report."           # already a space
    assert w("The report.", "\n") == "The report."
    assert w("The report.", "") == "The report."            # start of the field
    assert w("The report.", None) == "The report."          # unknown: leave it alone
    assert w(", and more", "d") == ", and more"             # punctuation attaches
    assert w("world", "(") == "world"
    assert w("ls -la", "$", terminal=True) == "ls -la"      # never in terminals


def test_modifier_keys_are_released_like_a_real_keyboard(monkeypatch):
    """⌘V must end with ⌘ released; otherwise macOS thinks ⌘ is held and the user's next click is a ⌘-click."""
    from parrot.backend.platform.macos import input as mi
    posted = []
    monkeypatch.setattr(mi.Quartz, "CGEventPost", lambda tap, ev: posted.append(ev))
    made = []

    def create(src, vk, down):
        ev = {"vk": vk, "down": down, "flags": None}
        made.append(ev)
        return ev

    monkeypatch.setattr(mi.Quartz, "CGEventCreateKeyboardEvent", create)
    monkeypatch.setattr(mi.Quartz, "CGEventSetFlags", lambda ev, f: ev.__setitem__("flags", f))
    monkeypatch.setattr(mi.Quartz, "CGEventSetIntegerValueField", lambda *a: None)
    assert mi.send_key("v", mi.CMD)
    seq = [(e["vk"], e["down"]) for e in posted]
    assert seq == [(55, True), (9, True), (9, False), (55, False)]
    assert posted[-1]["flags"] == 0                          # nothing left held
    posted.clear()
    assert mi.send_key("z", mi.CMD | mi.SHIFT)
    assert [e["down"] for e in posted] == [True, True, True, False, False, False] and posted[-1]["flags"] == 0


def test_caret_range_is_decoded_whatever_shape_pyobjc_returns(monkeypatch):
    """PyObjC returns CFRange as (ok, (location, length)); reading .location crashed and broke spacing."""
    from parrot.backend.platform.macos import ax

    class Struct:
        location, length = 12, 3

    for returned, expect in (((True, (293, 0)), (293, 0)), ((True, Struct()), (12, 3)), (Struct(), (12, 3))):
        monkeypatch.setattr(ax.AS, "AXValueGetValue", lambda rng, kind, out, r=returned: r)
        assert ax._cfrange(object()) == expect

    def boom(*a):
        raise ValueError("not a range")

    monkeypatch.setattr(ax.AS, "AXValueGetValue", boom)
    assert ax._cfrange(object()) is None


def test_replacing_a_selection_with_the_same_text_is_not_pasted_a_second_time(monkeypatch):
    """The field looks unchanged afterwards, which used to be read as 'ignored' and pasted on top: doubled text."""
    from parrot.apps import AppContext
    from parrot.backend.platform.base import InsertResult
    from parrot.backend.platform.macos import ax
    from parrot.backend.platform.macos import input as mi
    field = {"value": "All good here.", "selected": "All good here."}
    monkeypatch.setattr(ax, "trusted", lambda *a, **k: True)
    monkeypatch.setattr(ax, "focused_element", lambda pid=None: object())
    monkeypatch.setattr(ax, "char_before_caret", lambda el: None)
    monkeypatch.setattr(ax, "role", lambda el: "AXTextArea")
    monkeypatch.setattr(ax, "value", lambda el: field["value"])
    monkeypatch.setattr(ax, "selected_text", lambda el: field["selected"])
    monkeypatch.setattr(ax, "set_selected_text", lambda el, text: True)
    pasted = []
    monkeypatch.setattr(mi, "set_clipboard_text", lambda *a, **k: pasted.append(a) or True)
    monkeypatch.setattr(mi, "send_key", lambda *a, **k: pasted.append(a) or True)
    ctx = AppContext(process="textedit", bundle_id="com.apple.TextEdit")
    assert mi.insert_text("All good here.", ctx=ctx) == InsertResult.OK
    assert pasted == []
    field["selected"] = ""                                    # nothing selected and nothing changed: it was ignored
    monkeypatch.setattr(mi, "save_pasteboard", lambda: [])
    monkeypatch.setattr(mi, "change_count", lambda: 1)
    monkeypatch.setattr(mi, "wait_for_hands_off", lambda *a, **k: True)
    monkeypatch.setattr(mi, "_caret_xy", lambda pid: None)
    mi.insert_text("All good here.", ctx=ctx)
    assert pasted, "an ignored request must still fall back to pasting"


def test_screen_permission_is_seen_live_not_only_at_startup(monkeypatch):
    """CGPreflight keeps the answer from launch; other apps' window titles are readable only with the permission."""
    import os

    import Quartz

    from parrot.backend.platform import macos
    monkeypatch.setattr(Quartz, "CGPreflightScreenCaptureAccess", lambda: False)
    mine, other = os.getpid(), os.getpid() + 1
    windows = [{"kCGWindowLayer": 0, "kCGWindowOwnerPID": mine, "kCGWindowName": "Parrot"},
               {"kCGWindowLayer": 0, "kCGWindowOwnerPID": other},                       # no title: not allowed
               {"kCGWindowLayer": 25, "kCGWindowOwnerPID": other, "kCGWindowName": "Menu bar item"}]
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *a: windows)
    assert macos.sees_window_titles() is False
    assert macos.MacPlatform().permissions()["screen"] == "denied"
    windows[1]["kCGWindowName"] = "Inbox"                                               # just turned on
    assert macos.MacPlatform().permissions()["screen"] == "granted"


def test_a_closed_mail_app_is_started_before_the_draft_is_opened(monkeypatch):
    import threading

    from parrot import qtutil
    from parrot.backend.platform import base, macos
    events = []
    monkeypatch.setattr(macos, "mail_handler", lambda: ("/System/Applications/Mail.app", "com.apple.mail", False))
    monkeypatch.setattr(macos, "finished_launching", lambda bid: events.append("ready?") or True)
    monkeypatch.setattr(macos.subprocess, "run", lambda cmd, **k: events.append(("start", cmd[1], cmd[2])))
    monkeypatch.setattr(macos.time, "sleep", lambda s: None)
    monkeypatch.setattr(qtutil, "is_main_thread", lambda: False)
    monkeypatch.setattr(qtutil, "call_on_main", lambda fn, wait=False, timeout=3.0: fn())
    monkeypatch.setattr(base.Platform, "open_url", lambda self, url: events.append(("open", url[:7])) or True)
    plat = macos.MacPlatform()
    t = threading.Thread(target=lambda: plat.open_url("mailto:sam@example.com?subject=Hi"))
    t.start()
    t.join(5)
    assert events == [("start", "-g", "/System/Applications/Mail.app"), "ready?", ("open", "mailto:")]
    events.clear()
    monkeypatch.setattr(macos, "mail_handler", lambda: ("/System/Applications/Mail.app", "com.apple.mail", True))
    plat.open_url("mailto:sam@example.com")
    plat.open_url("https://example.com")
    assert events == [("open", "mailto:"), ("open", "https:/")]                         # running, or not email


def test_excel_block_address_and_applescript_literals():
    from parrot.backend.platform.macos.automation import _as_literal, block_address
    rows = [["Month", "Units", "Revenue"], ["Jan", "120", "=B2*25"], ["Feb", "95", "=B3*25"]]
    assert block_address("A1", rows) == "A1:C3"
    assert block_address("$B$3", rows) == "B3:D5"
    assert block_address("B3", [["x"]]) == "B3:B3"
    assert block_address("B3", []) is None and block_address("3B", rows) is None
    assert _as_literal('say "hi"') == '"say \\"hi\\""' and _as_literal(None) == '""' and _as_literal(12) == '"12"'


def test_an_excel_cell_with_a_line_break_or_a_tab_stays_one_cell():
    """The script that reads the selection, run on a made-up value (no Excel needed)."""
    import subprocess

    from parrot.backend.platform.macos import automation
    script = ('set addr to "$B$2:$C$3"\n'
              'set v to {{"line one" & linefeed & "line two", 12.0}, {"a" & tab & "b", "=SUM(B2)"}}\n'
              + automation._READ_VALUES)
    out = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=20).stdout
    rows, addr = automation.parse_selection(out.rstrip("\n"))
    assert addr == "B2" and rows == [["line one line two", "12"], ["a b", "=SUM(B2)"]]
