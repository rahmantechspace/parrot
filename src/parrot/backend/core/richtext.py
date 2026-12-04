"""Plain dictation -> HTML for rich editors (Outlook, Teams, Gmail, Jira), so layout survives a paste."""

from __future__ import annotations

import html as _html
import re

_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def text_to_html(text: str) -> str:
    """Paragraphs with a blank line between them, '- ' / '* ' lines as a list, single newlines as <br>.

    Blank lines are plain <br><br>: editors' paste cleaners (new Outlook especially) drop EMPTY blocks
    like <div><br></div>, which silently removed every blank line between paragraphs.
    """
    blocks = [b for b in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if b.strip()]
    out, prev = [], None
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if lines and all(_BULLET.match(ln) for ln in lines):
            tag = "ol" if re.match(r"^\s*\d", lines[0]) else "ul"
            items = "".join("<li>" + _html.escape(_BULLET.sub("", ln)) + "</li>" for ln in lines)
            out.append(f"<{tag}>{items}</{tag}>")
            prev = "list"
        else:
            if prev == "text":
                out.append("<br><br>")
            elif prev == "list":
                out.append("<br>")
            out.append("<br>".join(_html.escape(ln) for ln in lines))
            prev = "text"
    return "<div>" + "".join(out) + "</div>"


def dropfiles_bytes(paths) -> bytes:
    """Copied files as Windows keeps them on the clipboard (CF_HDROP): a DROPFILES header, then the paths as
    UTF-16, each ended by a zero, and one more zero to end the list."""
    import struct
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)        # names start at byte 20; fWide = 1
    return header + "".join(p + "\0" for p in paths).encode("utf-16-le") + b"\0\0"


def cf_html_bytes(fragment: str) -> bytes:
    """Wrap an HTML fragment in the Windows "HTML Format" clipboard header (byte offsets)."""
    head = ("Version:0.9\r\nStartHTML:{0:010d}\r\nEndHTML:{1:010d}\r\n"
            "StartFragment:{2:010d}\r\nEndFragment:{3:010d}\r\n")
    pre = "<html><body><!--StartFragment-->"
    post = "<!--EndFragment--></body></html>"
    dummy = head.format(0, 0, 0, 0)
    start_html = len(dummy.encode("utf-8"))
    start_frag = start_html + len(pre.encode("utf-8"))
    end_frag = start_frag + len(fragment.encode("utf-8"))
    end_html = end_frag + len(post.encode("utf-8"))
    return (head.format(start_html, end_html, start_frag, end_frag) + pre + fragment + post).encode("utf-8")


# Apps whose editors take HTML paste and keep its layout (by apps.py key or category).
RICH_APPS = {"outlook", "teams", "slack", "notion", "word", "onenote", "mail", "pages", "notes"}


def wants_html(app_key: str, categories=frozenset(), title: str = "") -> bool:
    if app_key in RICH_APPS or "email" in categories:
        return True
    if "browser" in categories:
        return bool(re.search(r"gmail|outlook|mail|jira|confluence|docs|notion|teams|slack|linear|asana",
                              title or "", re.I))
    return False
