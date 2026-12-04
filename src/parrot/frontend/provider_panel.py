"""Connect an AI provider: paste a key (or endpoint), Parrot recognises the provider, tests it live and keeps
the key (see secrets.py for where). Used by onboarding and Settings → AI providers."""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from parrot import secrets
from parrot.backend.ai import JOB_LABELS, JOBS
from parrot.backend.ai.models import catalog, model_cache
from parrot.frontend import icons, theme, widgets
from parrot.frontend.theme import p
from parrot.frontend.widgets import Button, Pill, StatusLine, label

BRAND = {"openai": ("#0F0F0F", "O"), "anthropic": ("#D97757", "A"), "gemini": ("#4285F4", "G"),
         "groq": ("#F55036", "Gq"), "xai": ("#111111", "x"), "openrouter": ("#6467F2", "OR"),
         "mistral": ("#FA520F", "M"), "deepseek": ("#4D6BFE", "D"), "ollama": ("#2B2B2B", "Ol"),
         "lmstudio": ("#6C47FF", "LM"), "azure": ("#0078D4", "Az"), "custom": ("#6B7280", "</>"),
         "local": ("#11A660", "◎")}


class Monogram(QWidget):
    def __init__(self, pid: str, size: int = 36):
        super().__init__()
        self.color, self.text = BRAND.get(pid, ("#6B7280", pid[:1].upper()))
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(QColor(self.color))
        r = QRectF(self.rect())
        g.drawRoundedRect(r, r.width() * 0.28, r.width() * 0.28)
        g.setPen(QColor("#FFFFFF"))
        g.setFont(theme.font(13 if len(self.text) < 3 else 11, theme.QFont.Weight.Bold))
        g.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text)


class _Signals(QObject):
    tested = Signal(str, bool, str, object)      # provider id, ok, message, models


class ProviderCard(QFrame):
    """One provider: header row (always) + connect area (expanded)."""

    changed = Signal(str)                        # provider id (connected / removed / models changed)

    def __init__(self, app, pid: str, expanded: bool = False, compact: bool = False):
        super().__init__()
        self.app, self.pid, self.spec = app, pid, catalog.SPECS[pid]
        self.compact = compact
        self.setObjectName("Card")
        self._sig = _Signals()
        self._sig.tested.connect(self._on_tested)
        self._models: list = model_cache.get(pid)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        # header
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(Monogram(pid))
        text = QVBoxLayout()
        text.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        nm = label(self.spec.name, "headline")
        nm.setStyleSheet("font-size: 14.5px; font-weight: 600;")
        name_row.addWidget(nm)
        if self.spec.badge:
            name_row.addWidget(Pill(self.spec.badge, "info" if self.spec.local else "neutral"))
        name_row.addStretch(1)
        text.addLayout(name_row)
        tag = label(self.spec.tagline, "callout", wrap=True)
        text.addWidget(tag)
        head.addLayout(text, 1)
        self.default_pill = Pill("Default", "accent")
        self.default_pill.hide()
        head.addWidget(self.default_pill, 0, Qt.AlignmentFlag.AlignTop)
        self.status = Pill("", "neutral")
        head.addWidget(self.status, 0, Qt.AlignmentFlag.AlignTop)
        self.chev = Button("", "ghost", "chevron-down", self.toggle, height=28)
        self.chev.setFixedWidth(32)
        head.addWidget(self.chev, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        # body
        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(48, 0, 0, 0)
        b.setSpacing(10)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText(self.spec.key_hint or "API key")
        self.key_edit.setClearButtonEnabled(True)
        self._eye = QAction(icons.icon("eye", p().text3, 16), "Show", self.key_edit)
        self._eye.triggered.connect(self._toggle_eye)
        self.key_edit.addAction(self._eye, QLineEdit.ActionPosition.TrailingPosition)
        self.key_edit.textChanged.connect(self._key_typed)
        self.key_edit.returnPressed.connect(self.test)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://your-endpoint/v1" if self.spec.id != "azure"
                                         else "https://NAME.openai.azure.com/openai/v1")
        self.url_edit.returnPressed.connect(self.test)
        cfg = (app.settings.get("providers") or {}).get(pid) or {}
        self.url_edit.setText(cfg.get("base_url") or ("" if self.spec.needs_base_url else self.spec.base_url))
        if self.spec.needs_key or pid in ("custom",):
            b.addWidget(label("API key", "overline"))
            b.addWidget(self.key_edit)
        if self.spec.needs_base_url or self.spec.local and self.spec.kind == "openai":
            b.addWidget(label("Server address", "overline"))
            b.addWidget(self.url_edit)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.test_btn = Button("Connect", "primary", "zap", self.test)
        row.addWidget(self.test_btn)
        if self.spec.key_url:
            link = Button("Get a key" if self.spec.needs_key else "Download", "ghost", "external",
                          lambda: QDesktopServices.openUrl(QUrl(self.spec.key_url)))
            row.addWidget(link)
        self.default_btn = Button("Use this one", "secondary", "check", self._make_default)
        self.default_btn.setToolTip("Use this provider for everything it can do; the others stay as backup")
        row.addWidget(self.default_btn)
        row.addStretch(1)
        self.remove_btn = Button("Remove", "danger", "trash", self.remove)
        row.addWidget(self.remove_btn)
        b.addLayout(row)
        self.result = StatusLine()
        b.addWidget(self.result)
        # model pickers (after connecting)
        self.models_box = QWidget()
        grid = QGridLayout(self.models_box)
        grid.setContentsMargins(0, 6, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.combos: dict[str, QComboBox] = {}
        self._shown: dict[str, str] = {}             # the model each box showed when it was last filled
        r = 0
        for job in JOBS:
            if job not in self.spec.jobs:
                continue
            grid.addWidget(label(JOB_LABELS[job], "callout"), r, 0)
            cb = QComboBox()
            cb.setEditable(True)
            cb.setMinimumWidth(260)
            # picked from the list, or typed and then left: never while a name is still being typed
            cb.activated.connect(lambda _i, j=job: self._model_changed(j))
            cb.lineEdit().editingFinished.connect(lambda j=job: self._model_changed(j))
            self.combos[job] = cb
            grid.addWidget(cb, r, 1)
            r += 1
        if not compact:
            b.addWidget(self.models_box)
        lay.addWidget(self.body)
        self.body.setVisible(expanded)
        self._show_chevron(expanded)
        self._fill_models()
        self.refresh()

    # ------------------------------------------------------------------ state
    def connected(self) -> bool:
        return self.app.controller.router.is_configured(self.pid)

    def refresh(self):
        ok = self.connected()
        key = secrets.get_key(self.pid)
        if ok:
            self.status.setText("Connected" + (f" · {secrets.mask(key)}" if key else ""))
            self.status.set_tone("accent")
        else:
            self.status.setText("Not set up")
            self.status.set_tone("neutral")
        self.remove_btn.setVisible(ok)
        self.default_btn.setVisible(ok and not getattr(self, "_is_default", False))
        self.default_pill.setVisible(ok and getattr(self, "_is_default", False))
        self.models_box.setVisible(ok and bool(self.combos) and not self.compact)
        self.test_btn.set_busy(False, "Test again" if ok else "Connect")
        if ok and key and not self.key_edit.text():
            self.key_edit.setPlaceholderText(f"Saved on this computer ({secrets.mask(key)}). Paste a new key to replace it")

    def set_default(self, is_default: bool):
        self._is_default = bool(is_default)
        self.default_pill.setVisible(self._is_default and self.connected())
        self.default_btn.setVisible(self.connected() and not self._is_default)

    def _make_default(self):
        self.app.set_default_provider(self.pid)
        self.changed.emit(self.pid)

    def toggle(self):
        vis = not self.body.isVisible()
        self.body.setVisible(vis)
        self._show_chevron(vis)
        if vis and (self.spec.needs_key and not self.connected()):
            QTimer.singleShot(0, self.key_edit.setFocus)

    def _show_chevron(self, open_: bool) -> None:
        """Pointing right while closed, down while open."""
        self.chev.icon_name = "chevron-down" if open_ else "chevron-right"
        self.chev.refresh_theme()
        hint = "Hide details" if open_ else "Show details"
        self.chev.setToolTip(hint)
        self.chev.setAccessibleName(f"{hint}: {self.spec.name}")

    def expand(self):
        if not self.body.isVisible():
            self.toggle()

    def _toggle_eye(self):
        pw = self.key_edit.echoMode() == QLineEdit.EchoMode.Password
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Normal if pw else QLineEdit.EchoMode.Password)
        self._eye.setIcon(icons.icon("eye-off" if pw else "eye", p().text3, 16))

    def _key_typed(self, text: str):
        clean = text.strip().strip('"\'')
        if clean != text:
            self.key_edit.blockSignals(True)
            self.key_edit.setText(clean)
            self.key_edit.blockSignals(False)
        self.key_edit.setProperty("state", "")
        self.key_edit.style().polish(self.key_edit)
        # a full pasted key: test straight away
        if catalog.looks_like_key(clean) and len(clean) > 30 and not getattr(self, "_testing", False):
            QTimer.singleShot(250, self.test)

    # ------------------------------------------------------------------ test & save
    def test(self):
        if getattr(self, "_testing", False):
            return            # one check at a time: its answer saves the key it checked, not one pasted since
        key = self.key_edit.text().strip() or (secrets.get_key(self.pid) or "")
        url = self.url_edit.text().strip() or None
        if self.spec.needs_key and not key:
            self.result.error("Paste your API key first.")
            return
        if self.spec.needs_base_url and not url:
            self.result.error("Add the server address first.")
            return
        self._testing = True
        self._pending = (key, url)
        self.test_btn.set_busy(True, "Checking…")
        self.result.busy(f"Checking with {self.spec.name}…")

        def work():
            ok, msg, models = self.app.controller.router.test(self.pid, key or None, url)
            self._sig.tested.emit(self.pid, ok, msg, models)
        threading.Thread(target=work, daemon=True, name="provider-test").start()

    def _on_tested(self, pid, ok, msg, models):
        self._testing = False
        key, url = self._pending
        if not ok:
            self.test_btn.set_busy(False, "Try again")
            self.result.error(msg)
            self.key_edit.setProperty("state", "error")
            self.key_edit.style().polish(self.key_edit)
            return
        if key:
            secrets.set_key(pid, key)
        providers = dict(self.app.settings.get("providers") or {})
        cfg = dict(providers.get(pid) or {})
        cfg["enabled"] = True
        if url and (self.spec.needs_base_url or url != self.spec.base_url):
            cfg["base_url"] = url
        providers[pid] = cfg
        order = list(self.app.settings.get("provider_order") or [])
        if pid not in order:
            order.append(pid)
        self.app.settings.update({"providers": providers, "provider_order": order})
        self._models = models or []
        model_cache.save(pid, self._models)
        self.key_edit.clear()
        self.key_edit.setProperty("state", "ok")
        self.key_edit.style().polish(self.key_edit)
        self.result.ok(msg)
        self._fill_models()
        self.refresh()
        self.app.apply_settings()
        self.changed.emit(pid)

    def remove(self):
        if not widgets.confirm(self, f"Remove {self.spec.name}",
                               f"Remove {self.spec.name} and delete its key from this computer?"):
            return
        secrets.set_key(self.pid, None)
        providers = dict(self.app.settings.get("providers") or {})
        providers.pop(self.pid, None)
        self.app.settings.set("providers", providers)
        model_cache.forget(self.pid)
        self.result.clear()
        self.refresh()
        self.app.apply_settings()
        self.changed.emit(self.pid)

    # ------------------------------------------------------------------ models
    def _fill_models(self):
        self._models = model_cache.get(self.pid) or self._models
        cfg = (self.app.settings.get("providers") or {}).get(self.pid) or {}
        chosen = cfg.get("models") or {}
        for job, cb in self.combos.items():
            current = chosen.get(job) or model_cache.best(self.pid, job) or self.spec.defaults.get(job) or ""
            names = model_cache.choices(self.pid, job, current)
            cb.blockSignals(True)
            cb.clear()
            cb.addItems(names)
            cb.setCurrentText(current or (names[0] if names else ""))
            cb.blockSignals(False)
            self._shown[job] = cb.currentText().strip()

    def _model_changed(self, job):
        providers = dict(self.app.settings.get("providers") or {})
        cfg = dict(providers.get(self.pid) or {})
        models = dict(cfg.get("models") or {})
        val = self.combos[job].currentText().strip()
        if not val or models.get(job) == val or (job not in models and val == self._shown.get(job)):
            return                                   # empty, or what is in use already
        models[job] = val
        cfg["models"] = models
        providers[self.pid] = cfg
        self.app.settings.set("providers", providers)
        self.app.apply_settings()
        self.changed.emit(self.pid)


class KeyPasteBox(QFrame):
    """'Paste any API key' - recognises the provider and jumps to its card."""

    WHOLE_KEY = 24            # characters: shorter than this, the key is probably still being typed

    def __init__(self, on_detect: Callable[[str, str], None]):
        super().__init__()
        self.setObjectName("Callout")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(6)
        lay = QHBoxLayout()
        lay.setSpacing(10)
        box.addLayout(lay)
        self.hint = label("", "caption", wrap=True)
        self.hint.hide()
        ic = label()
        ic.setPixmap(icons.pixmap("key", 18, p().accent))
        lay.addWidget(ic)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText("Paste any API key. Parrot recognizes the provider")
        self.edit.textChanged.connect(self._changed)
        lay.addWidget(self.edit, 1)
        box.addWidget(self.hint)
        self.on_detect = on_detect

    def _changed(self, text):
        k = text.strip().strip('"\'')
        pid = catalog.detect_provider(k)
        if pid and catalog.looks_like_key(k):
            self.edit.clear()
            self.hint.hide()
            self.on_detect(pid, k)
            return
        # a whole key that names no provider (Mistral, Azure, a company's own server): say where it goes
        unknown = len(k) >= self.WHOLE_KEY and " " not in k
        self.hint.setText("I can't tell which provider this key is from. Open that provider below and paste it "
                          "there." if unknown else "")
        self.hint.setVisible(unknown)
