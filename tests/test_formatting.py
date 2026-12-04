"""Emails and chats keep their layout when pasted: blank lines, bullets, sign-off with the name."""
import sys

import pytest

from parrot.apps import AppContext
from parrot.backend.core import richtext, workplace
from parrot.backend.integrations import mentions

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard")

EMAIL = ("Dear Meera,\n\nI hope you are doing well.\n\nWe found a few bugs:\n\n- The login page fails.\n"
         "- Password resets fail.\n\nCould we look at these together?\n\nBest regards,\nRahman")


def test_email_text_becomes_paragraphs_and_a_real_list():
    html = richtext.text_to_html(EMAIL)
    assert html.startswith("<div>Dear Meera,<br><br>I hope you are doing well.<br><br>We found a few bugs:")
    assert "<ul><li>The login page fails.</li><li>Password resets fail.</li></ul>" in html
    assert html.endswith("Could we look at these together?<br><br>Best regards,<br>Rahman</div>")
    assert "<div><br></div>" not in html            # empty blocks get stripped by Outlook's paste cleaner


def test_html_is_escaped():
    assert richtext.text_to_html("a < b & c\n\nx") == "<div>a &lt; b &amp; c<br><br>x</div>"


def test_cf_html_offsets_point_at_the_fragment():
    raw = richtext.cf_html_bytes("<div>Hi</div>")
    head = raw.decode("utf-8")
    start = int(head.split("StartFragment:")[1][:10])
    end = int(head.split("EndFragment:")[1][:10])
    assert raw[start:end] == b"<div>Hi</div>"


def test_copied_files_are_packed_the_way_windows_keeps_them():
    import struct

    from parrot.backend.core.richtext import dropfiles_bytes
    data = dropfiles_bytes(("C:\\a.txt", "C:\\dir\\b c.png"))
    offset, _x, _y, _nc, wide = struct.unpack("<IiiII", data[:20])
    assert (offset, wide) == (20, 1)
    names = data[20:].decode("utf-16-le")
    assert names == "C:\\a.txt\0C:\\dir\\b c.png\0\0"          # each name ends with a zero, the list with one more


@windows_only
def test_rich_editors_are_chromium_windows_only():
    from parrot.backend.platform.windows import input as winctx
    assert winctx._rich_editor("Chrome_WidgetWin_1")
    assert not winctx._rich_editor("_WwG")            # Word: plain text keeps its own styles
    assert not winctx._rich_editor("Edit")            # Notepad


def test_html_paste_for_email_and_web_editors():
    assert richtext.wants_html("outlook", frozenset({"email"}))
    assert richtext.wants_html("chrome", frozenset({"browser"}), "Compose - Gmail")
    assert not richtext.wants_html("chrome", frozenset({"browser"}), "Stack Overflow")
    assert not richtext.wants_html("notepad", frozenset({"docs"}))


def test_email_signoff_rule_uses_the_name():
    rule = workplace.signoff_rule("Rahman")
    assert "Rahman" in rule and "blank line" in rule
    assert workplace.is_email(AppContext(process="olk.exe", title="New mail"))
    assert workplace.is_email(AppContext(process="chrome.exe", title="Compose - Gmail"))
    assert workplace.is_email(AppContext(process="mail", bundle_id="com.apple.mail"))
    assert not workplace.is_email(AppContext(process="chrome.exe", title="[PAR-1] Login - Jira"))
    assert "sender's name" not in workplace.signoff_rule("")


def test_a_space_after_a_mention_chip_is_typed_not_pasted():
    log = []

    class Picker:
        def snapshot(self):
            return set()

        def pick(self, name, before):
            return True
    mentions.insert("{{M1}} kaise ho dost?", ["Meera Agarwal"], paste=lambda s: log.append(("paste", s)),
                    type_text=lambda s: log.append(("type", s)), picker=Picker(), settle=0)
    assert log == [("type", "@Meer"), ("type", " "), ("paste", "kaise ho dost?")]
    log.clear()
    mentions.insert("Dear {{M1}},\n\nHello", ["Meera Agarwal"], paste=lambda s: log.append(("paste", s)),
                    type_text=lambda s: log.append(("type", s)), picker=Picker(), settle=0)
    assert log[-1] == ("paste", ",\n\nHello")           # punctuation right after the chip: no extra space


@windows_only
def test_a_copied_picture_survives_a_paste_by_parrot():
    """A screenshot on the clipboard, then Parrot borrows the clipboard for its text: the picture comes back."""
    import struct

    import win32clipboard
    import win32con

    from parrot.backend.platform.windows import input as winctx
    dib = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 32, 0, 4, 0, 0, 0, 0) + b"\x10\x20\x30\xff"   # one pixel
    win32clipboard.OpenClipboard()
    win32clipboard.EmptyClipboard()
    win32clipboard.SetClipboardData(win32con.CF_DIB, dib)
    win32clipboard.CloseClipboard()
    saved = winctx.save_clipboard()
    assert saved and saved[0][0] == win32con.CF_DIB
    assert winctx.set_clipboard_text("dictated words", private=True)
    assert winctx.get_clipboard_text() == "dictated words"
    assert winctx.restore_clipboard(saved)
    win32clipboard.OpenClipboard()
    try:
        assert win32clipboard.GetClipboardData(win32con.CF_DIB) == dib
        assert not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    assert winctx.restore_clipboard([]) and winctx.save_clipboard() == []      # empty stays empty


@windows_only
def test_clipboard_write_retries_when_the_source_app_is_still_busy(monkeypatch):
    from parrot.backend.platform.windows import input as winctx
    """Excel right after Ctrl+C: 'SetClipboardData: The handle is invalid' crashed a spreadsheet command."""
    calls = {"set": 0}

    class Clip:
        def OpenClipboard(self): pass
        def CloseClipboard(self): pass
        def EmptyClipboard(self): pass

        def SetClipboardData(self, fmt, data):
            calls["set"] += 1
            if calls["set"] == 1:
                raise OSError(6, "SetClipboardData", "The handle is invalid.")
    monkeypatch.setattr(winctx, "win32clipboard", Clip())
    assert winctx.set_clipboard_text("hello") is True and calls["set"] == 2


@windows_only
def test_clipboard_write_gives_up_quietly(monkeypatch):
    from parrot.backend.platform.windows import input as winctx
    class Clip:
        def OpenClipboard(self): pass
        def CloseClipboard(self): pass
        def EmptyClipboard(self): pass

        def SetClipboardData(self, fmt, data):
            raise OSError(6, "SetClipboardData", "The handle is invalid.")
    monkeypatch.setattr(winctx, "win32clipboard", Clip())
    assert winctx.set_clipboard_text("hello", attempts=2) is False          # no exception
