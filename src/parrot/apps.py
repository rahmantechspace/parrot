"""Which app is the user typing in? One registry for Windows exe names and macOS bundle ids.

Everything that depends on the target app (writing styles, workplace tone, chat-vs-email rules, spreadsheet
actions, @mentions) asks this module with an :class:`AppContext`, so the same rule works on both systems:
``"outlook"`` matches ``OUTLOOK.EXE``, ``olk.exe`` (new Outlook) and ``com.microsoft.Outlook``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# key: (display name, windows exe names, macOS bundle ids (prefix match if ending with "*"), categories)
KNOWN_APPS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...], frozenset]] = {}


def _app(key, name, win=(), mac=(), cats=()):
    KNOWN_APPS[key] = (name, tuple(w.lower() for w in win), tuple(m.lower() for m in mac), frozenset(cats))


# --- communication
_app("outlook", "Outlook", ("outlook.exe", "olk.exe", "hxoutlook.exe"), ("com.microsoft.outlook",), ("email",))
_app("thunderbird", "Thunderbird", ("thunderbird.exe",), ("org.mozilla.thunderbird",), ("email",))
_app("mail", "Mail", (), ("com.apple.mail",), ("email",))
_app("spark", "Spark", ("spark.exe",), ("com.readdle.smartemail-mac", "com.readdle.spark*"), ("email",))
_app("airmail", "Airmail", (), ("it.bloop.airmail2",), ("email",))
_app("teams", "Teams", ("ms-teams.exe", "teams.exe", "msteams.exe"), ("com.microsoft.teams2", "com.microsoft.teams"),
     ("chat",))
_app("slack", "Slack", ("slack.exe",), ("com.tinyspeck.slackmacgap",), ("chat",))
_app("whatsapp", "WhatsApp", ("whatsapp.exe", "whatsapp.root.exe"), ("net.whatsapp.whatsapp", "desktop.whatsapp"),
     ("chat",))
_app("discord", "Discord", ("discord.exe",), ("com.hnc.discord",), ("chat",))
_app("telegram", "Telegram", ("telegram.exe",), ("ru.keepcoder.telegram", "org.telegram.desktop"), ("chat",))
_app("signal", "Signal", ("signal.exe",), ("org.whispersystems.signal-desktop",), ("chat",))
_app("messenger", "Messenger", ("messenger.exe",), ("com.facebook.archon",), ("chat",))
_app("messages", "Messages", (), ("com.apple.mobilesms",), ("chat",))
_app("skype", "Skype", ("skype.exe",), ("com.skype.skype",), ("chat",))
_app("zoom", "Zoom", ("zoom.exe",), ("us.zoom.xos",), ("chat", "meeting"))
_app("mattermost", "Mattermost", ("mattermost.exe",), ("mattermost.desktop",), ("chat",))
_app("wechat", "WeChat", ("wechat.exe", "weixin.exe"), ("com.tencent.xinwechat",), ("chat",))
_app("element", "Element", ("element.exe",), ("im.riot.app",), ("chat",))
# --- AI assistants (chat-like: questions there are for the AI, typed not answered)
_app("claude", "Claude", ("claude.exe",), ("com.anthropic.claudefordesktop",), ("chat", "ai"))
_app("chatgpt", "ChatGPT", ("chatgpt.exe",), ("com.openai.chat",), ("chat", "ai"))
_app("perplexity", "Perplexity", ("perplexity.exe",), ("ai.perplexity.mac",), ("ai",))
# --- office & docs
_app("word", "Word", ("winword.exe",), ("com.microsoft.word",), ("docs",))
_app("excel", "Excel", ("excel.exe",), ("com.microsoft.excel",), ("sheet",))
_app("powerpoint", "PowerPoint", ("powerpnt.exe",), ("com.microsoft.powerpoint",), ("slides",))
_app("onenote", "OneNote", ("onenote.exe",), ("com.microsoft.onenote.mac",), ("docs",))
_app("numbers", "Numbers", (), ("com.apple.iwork.numbers",), ("sheet",))
_app("pages", "Pages", (), ("com.apple.iwork.pages",), ("docs",))
_app("keynote", "Keynote", (), ("com.apple.iwork.keynote",), ("slides",))
_app("libreoffice", "LibreOffice", ("soffice.bin", "soffice.exe", "scalc.exe", "swriter.exe"),
     ("org.libreoffice.script",), ("docs",))
_app("notion", "Notion", ("notion.exe",), ("notion.id",), ("docs",))
_app("obsidian", "Obsidian", ("obsidian.exe",), ("md.obsidian",), ("docs",))
_app("evernote", "Evernote", ("evernote.exe",), ("com.evernote.evernote",), ("docs",))
_app("logseq", "Logseq", ("logseq.exe",), ("com.electron.logseq",), ("docs",))
_app("notes", "Notes", (), ("com.apple.notes",), ("docs",))
_app("bear", "Bear", (), ("net.shinyfrog.bear",), ("docs",))
_app("textedit", "TextEdit", (), ("com.apple.textedit",), ("docs",))
_app("notepad", "Notepad", ("notepad.exe",), (), ("docs",))
# --- code
_app("vscode", "VS Code", ("code.exe",), ("com.microsoft.vscode", "com.microsoft.vscodeinsiders"), ("code",))
_app("cursor", "Cursor", ("cursor.exe",), ("com.todesktop.230313mzl4w4u92",), ("code",))
_app("windsurf", "Windsurf", ("windsurf.exe",), ("com.exafunction.windsurf",), ("code",))
_app("zed", "Zed", ("zed.exe",), ("dev.zed.zed",), ("code",))
_app("visualstudio", "Visual Studio", ("devenv.exe",), (), ("code",))
_app("jetbrains", "JetBrains IDE", ("idea64.exe", "pycharm64.exe", "webstorm64.exe", "rider64.exe", "goland64.exe",
                                     "clion64.exe", "phpstorm64.exe", "datagrip64.exe", "rustrover64.exe"),
     ("com.jetbrains.*", "com.google.android.studio"), ("code",))
_app("xcode", "Xcode", (), ("com.apple.dt.xcode",), ("code",))
_app("sublime", "Sublime Text", ("sublime_text.exe",), ("com.sublimetext.*",), ("code",))
_app("notepadpp", "Notepad++", ("notepad++.exe",), (), ("code",))
_app("terminal", "Terminal", ("windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "wezterm-gui.exe",
                              "alacritty.exe", "conhost.exe"),
     ("com.apple.terminal", "com.googlecode.iterm2", "dev.warp.warp-stable", "com.mitchellh.ghostty",
      "com.github.wez.wezterm", "org.alacritty", "net.kovidgoyal.kitty"), ("code", "terminal"))
# --- browsers (the tab title decides the style)
_app("chrome", "Chrome", ("chrome.exe",), ("com.google.chrome", "com.google.chrome.beta"), ("browser",))
_app("edge", "Edge", ("msedge.exe",), ("com.microsoft.edgemac",), ("browser",))
_app("firefox", "Firefox", ("firefox.exe",), ("org.mozilla.firefox",), ("browser",))
_app("safari", "Safari", (), ("com.apple.safari",), ("browser",))
_app("brave", "Brave", ("brave.exe",), ("com.brave.browser",), ("browser",))
_app("arc", "Arc", ("arc.exe",), ("company.thebrowser.browser",), ("browser",))
_app("opera", "Opera", ("opera.exe",), ("com.operasoftware.opera",), ("browser",))
_app("vivaldi", "Vivaldi", ("vivaldi.exe",), ("com.vivaldi.vivaldi",), ("browser",))
_app("comet", "Comet", ("comet.exe",), ("ai.perplexity.comet",), ("browser",))
_app("dia", "Dia", ("dia.exe",), ("company.thebrowser.dia",), ("browser",))
_app("atlas", "ChatGPT Atlas", ("atlas.exe",), ("com.openai.atlas",), ("browser",))
_app("zen", "Zen", ("zen.exe",), ("app.zen-browser.zen",), ("browser",))
_app("orion", "Orion", (), ("com.kagi.kagimacos",), ("browser",))
_app("duckduckgo", "DuckDuckGo", ("duckduckgo.exe",), ("com.duckduckgo.macos.browser",), ("browser",))
_app("chromium", "Chromium", ("chromium.exe",), ("org.chromium.chromium",), ("browser",))
# --- remote desktops (people work inside them: keep the parrot visible over them)
_app("remote", "Remote Desktop", ("msrdc.exe", "mstsc.exe", "windows365.exe", "windowsapp.exe", "remotedesktop.exe",
                                  "vmconnect.exe", "vmware-view.exe", "wfica32.exe", "cdviewer.exe"),
     ("com.microsoft.rdc.macos", "com.citrix.receiver.icaviewer.mac", "com.vmware.horizon"), ("remote",))
# --- the desktop itself
_app("desktop", "Desktop", ("explorer.exe",), ("com.apple.finder",), ("desktop",))

_BY_EXE: dict[str, str] = {}
_BY_BUNDLE: dict[str, str] = {}
_BUNDLE_PREFIXES: list[tuple[str, str]] = []
for _k, (_n, _wins, _macs, _c) in KNOWN_APPS.items():
    for _w in _wins:
        _BY_EXE[_w] = _k
    for _m in _macs:
        if _m.endswith("*"):
            _BUNDLE_PREFIXES.append((_m[:-1], _k))
        else:
            _BY_BUNDLE[_m] = _k


def key_for_process(process: str | None, bundle_id: str | None = None) -> str | None:
    """Registry key for an exe name ("OUTLOOK.EXE") or a bundle id ("com.microsoft.Outlook"); None if unknown."""
    b = (bundle_id or "").strip().lower()
    if b:
        if b in _BY_BUNDLE:
            return _BY_BUNDLE[b]
        for prefix, k in _BUNDLE_PREFIXES:
            if b.startswith(prefix):
                return k
    p = (process or "").strip().lower()
    if not p:
        return None
    if p in KNOWN_APPS:
        return p
    if p in _BY_EXE:
        return _BY_EXE[p]
    if p in _BY_BUNDLE:
        return _BY_BUNDLE[p]
    if not p.endswith(".exe") and p + ".exe" in _BY_EXE:
        return _BY_EXE[p + ".exe"]
    return None


@dataclass(frozen=True)
class AppContext:
    """The foreground app at the start of a session."""

    process: str = ""          # Windows: exe name lowercased; macOS: the app's name lowercased
    title: str = ""            # window title (the tab title in browsers)
    bundle_id: str = ""        # macOS bundle identifier ("" on Windows)
    name: str = ""             # what the OS calls the app ("Microsoft Outlook")
    pid: int = 0
    window: int = 0            # HWND on Windows, CGWindowID on macOS (0 = unknown)
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def key(self) -> str:
        """Stable cross-platform id ("outlook"), or the normalised process name for unknown apps."""
        return key_for_process(self.process, self.bundle_id) or (self.process or "").lower().removesuffix(".exe")

    @property
    def known(self) -> bool:
        return key_for_process(self.process, self.bundle_id) is not None

    @property
    def categories(self) -> frozenset:
        info = KNOWN_APPS.get(self.key)
        return info[3] if info else frozenset()

    @property
    def label(self) -> str:
        """Short friendly name for the UI ("Outlook", "VS Code")."""
        info = KNOWN_APPS.get(self.key)
        if info:
            return info[0]
        if self.name:
            return re.sub(r"^Microsoft\s+", "", self.name)
        return (self.process or "app").removesuffix(".exe").capitalize()

    def is_browser(self) -> bool:
        return "browser" in self.categories or not self.process

    def matches(self, entry: str) -> bool:
        """Does a persona/rule app entry ("outlook", "OUTLOOK.EXE", "com.microsoft.Outlook") mean this app?"""
        e = (entry or "").strip().lower()
        if not e:
            return False
        if e in (self.key, (self.process or "").lower(), (self.bundle_id or "").lower()):
            return True
        return key_for_process(e) == self.key and self.known

    def describe(self) -> str:
        """"proc | title" string, the shape older heuristics expect."""
        return f"{self.key} | {self.title}"


EMPTY = AppContext()


def label_for(process: str) -> str:
    """Friendly label for a stored process/app key (history, settings lists)."""
    k = key_for_process(process)
    if k:
        return KNOWN_APPS[k][0]
    return (process or "app").removesuffix(".exe").capitalize()


def has_category(ctx: AppContext, category: str) -> bool:
    return category in ctx.categories


_CHAT_TITLES = re.compile(r"whatsapp|slack|discord|microsoft teams|\bteams\b|messenger|telegram|"
                          r"google chat|chatgpt|\bclaude\b|gemini|copilot|\bgrok\b", re.I)


def is_chat(ctx: AppContext) -> bool:
    """A chat app or a chat web app in a browser tab."""
    return "chat" in ctx.categories or (ctx.is_browser() and bool(_CHAT_TITLES.search(ctx.title or "")))
