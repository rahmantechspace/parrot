"""Settings → AI providers: paste a key (auto-detected), or pick a provider; offline speech-to-text; what does
which job; budget and speed options."""

from __future__ import annotations

import logging
import os
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QHBoxLayout, QWidget

from parrot.backend.ai.models import catalog, model_cache
from parrot.backend.ai.providers.base import JOB_LABELS, JOBS
from parrot.frontend.pages.base import Page
from parrot.frontend.provider_panel import KeyPasteBox, ProviderCard
from parrot.frontend.widgets import SettingRow, Toggle, label

log = logging.getLogger(__name__)
BUILT_IN = "__system__"                # "provider" choice for reading aloud with the computer's own voices

MAIN, MORE, LOCAL = catalog.GROUPS["main"], catalog.GROUPS["more"], catalog.GROUPS["local"]


class ProvidersPage(Page):
    _models_ready = Signal()

    title = "AI providers"
    subtitle = ("Parrot works with the AI you choose. Paste a key and it connects. Your key stays in your "
                "computer's keychain and goes only to that provider.")
    icon = "key"

    def build(self):
        self.cards: dict[str, ProviderCard] = {}
        self.content.addWidget(KeyPasteBox(self._detected))
        # what's being used
        self.summary = self.card("In use now", "Choose the provider and the model for each job. Other connected "
                                 "providers stay as backup: they only step in for a job your choice can't do, or "
                                 "if it fails.")
        self.default_box = QComboBox()
        self.default_box.setMinimumWidth(220)
        self.default_box.activated.connect(self._default_picked)
        self.default_row = SettingRow("Use", "Automatic uses the first connected provider and can race two for "
                                      "speed. Pick one to spend only that key.", self.default_box)
        self.summary.add(self.default_row)
        self.summary_rows = QWidget()
        self.summary_lay = QHBoxLayout(self.summary_rows)
        self.summary.add(self.summary_rows)
        grid_host = QWidget()
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        self._job_rows: dict[str, tuple[QComboBox, QComboBox]] = {}
        grid.addWidget(label("JOB", "overline"), 0, 0)
        grid.addWidget(label("PROVIDER", "overline"), 0, 1)
        grid.addWidget(label("MODEL", "overline"), 0, 2)
        for i, job in enumerate(JOBS, start=1):
            grid.addWidget(label(JOB_LABELS[job], "callout"), i, 0)
            prov = QComboBox()
            prov.setMinimumWidth(230)
            prov.setToolTip("Which provider does this job. Default follows your choice above.")
            prov.activated.connect(lambda _i, j=job: self._job_provider_picked(j))
            model = QComboBox()
            model.setEditable(True)                       # any model id can be typed, not only the listed ones
            model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            model.setMinimumWidth(240)
            model.setToolTip("Pick a model, or type any model name your account has.")
            comp = model.completer()
            if comp is not None:                          # type a few letters to filter a long list
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setCompletionMode(comp.CompletionMode.PopupCompletion)
            model.activated.connect(lambda _i, j=job: self._job_model_picked(j))
            model.lineEdit().editingFinished.connect(lambda j=job: self._job_model_picked(j))
            self._job_rows[job] = (prov, model)
            grid.addWidget(prov, i, 1)
            grid.addWidget(model, i, 2)
        grid.setColumnStretch(2, 1)
        self.summary.add(grid_host)
        from parrot.frontend.voice_picker import VoicePicker
        self.voice_picker = VoicePicker(self.app, width=280)
        self.voice_row = SettingRow("Read-aloud voice", "", self.voice_picker)
        self.summary.add(self.voice_row)
        self.models_note = label("", "caption", wrap=True)
        self.summary.add(self.models_note)
        self.summary_rows.hide()
        # providers
        self.content.addWidget(label("CLOUD PROVIDERS", "overline"))
        for pid in MAIN:
            self._add(pid)
        self.content.addWidget(label("MORE PROVIDERS", "overline"))
        for pid in MORE:
            self._add(pid)
        self.content.addWidget(label("ON THIS COMPUTER", "overline"))
        self._add("local")
        for pid in LOCAL:
            self._add(pid)
        # options
        opts = self.card("Options")
        self.hedge = Toggle(bool(self.settings.get("hedge_polish", True)),
                            lambda on: self._set("hedge_polish", on))
        opts.add(SettingRow("Race two providers for clean-up",
                            "With Automatic: sends dictation clean-up to two providers at once and uses whichever "
                            "answers first. Faster, but spends both keys. Off whenever you pick one provider above.",
                            self.hedge))
        budget = QDoubleSpinBox()
        budget.setRange(0, 10000)
        budget.setDecimals(0)
        budget.setPrefix("$ ")
        budget.setSpecialValueText("No budget")
        budget.setValue(float(self.settings.get("budget_monthly_usd") or 0))
        budget.setFixedWidth(130)
        budget.valueChanged.connect(lambda v: self._set("budget_monthly_usd", v or None))
        opts.add(SettingRow("Monthly budget", "Parrot warns you at 80% and 95% (estimated from your usage).",
                            budget))
        self._models_ready.connect(self._models_arrived)
        self.refresh()
        self._refresh_model_lists()

    def _add(self, pid):
        c = ProviderCard(self.app, pid)
        c.changed.connect(lambda _p: self.refresh())
        self.cards[pid] = c
        self.content.addWidget(c)

    def _detected(self, pid: str, key: str):
        card = self.cards.get(pid)
        if card is None:
            return
        card.expand()
        card.key_edit.setText(key)
        QTimer.singleShot(50, lambda: self.ensureWidgetVisible(card, 0, 60))

    def _default_picked(self, _i):
        self.app.set_default_provider(self.default_box.currentData())
        self.refresh()

    def _fill_default_box(self, router):
        connected = router.configured()
        current = router.default_provider()
        self.default_box.blockSignals(True)
        self.default_box.clear()
        self.default_box.addItem("Automatic", None)
        for pid in connected:
            self.default_box.addItem(catalog.SPECS[pid].name, pid)
        i = self.default_box.findData(current) if current else 0
        self.default_box.setCurrentIndex(max(0, i))
        self.default_box.blockSignals(False)
        self.default_row.setVisible(len(connected) > 1)       # nothing to choose with one provider
        self.hedge.setEnabled(current is None)

    # ------------------------------------------------------------------ per-job provider and model
    def _fill_job_rows(self, router):
        for job, (prov, model) in self._job_rows.items():
            able = router.able(job)
            pinned = router.job_override(job)
            chain = router.chain(job)
            prov.blockSignals(True)
            model.blockSignals(True)
            prov.clear()
            model.clear()
            if not able:
                prov.addItem("Not set up", None)
                prov.setEnabled(False)
                model.setEnabled(False)
                model.setEditText("")
            else:
                prov.setEnabled(True)
                model.setEnabled(True)
                prov.addItem(f"Default ({catalog.SPECS[able[0]].name})", None)
                for pid in able:
                    prov.addItem(catalog.SPECS[pid].name, pid)
                prov.setCurrentIndex(prov.findData(pinned.provider) if pinned else 0)
                using = chain[0]
                model.addItems(model_cache.choices(using.provider, job, using.model))
                model.setCurrentText(using.model)
                model.setProperty("pid", using.provider)
            if job == "tts":                               # reading aloud can also use the computer's own voices
                prov.setEnabled(True)
                prov.addItem("Built-in voice (free, offline)", BUILT_IN)
                if (self.settings.get("voice_engine") or "system") != "cloud" or not able:
                    prov.setCurrentIndex(prov.findData(BUILT_IN))
                    model.clear()
                    model.setEditText("On this computer")
                    model.setEnabled(False)
            prov.blockSignals(False)
            model.blockSignals(False)

    def _job_provider_picked(self, job: str):
        prov, _model = self._job_rows[job]
        pid = prov.currentData()
        if job == "tts":                                   # built-in voice, or a cloud voice
            self.settings.set("voice_engine", "system" if pid == BUILT_IN else "cloud")
            if pid == BUILT_IN:
                self.refresh()
                return
        routes = dict(self.settings.get("routes") or {})
        if pid is None:
            routes.pop(job, None)                          # back to the default provider
        else:
            routes[job] = [f"{pid}:{self.ctrl.router.default_model(pid, job)}"]
        self._set("routes", routes)
        self.refresh()

    def _job_model_picked(self, job: str):
        prov, model = self._job_rows[job]
        if not model.isEnabled():
            return
        name = model.currentText().strip()
        pid = model.property("pid")
        chain = self.ctrl.router.chain(job)
        if not name or not pid or (chain and chain[0].provider == pid and chain[0].model == name):
            return                                          # nothing changed
        providers = dict(self.settings.get("providers") or {})
        cfg = dict(providers.get(pid) or {})
        cfg["models"] = {**(cfg.get("models") or {}), job: name}
        providers[pid] = cfg
        self.settings.set("providers", providers)
        if prov.currentData():                              # this job is pinned to a provider: pin the model too
            routes = dict(self.settings.get("routes") or {})
            routes[job] = [f"{pid}:{name}"]
            self.settings.set("routes", routes)
        self.app.apply_settings()
        card = self.cards.get(pid)
        if card is not None:
            card._fill_models()
        self.refresh()

    # ------------------------------------------------------------------ model lists
    def _refresh_model_lists(self):
        """Fetch each connected provider's model list in the background when the saved one is old or missing."""
        router = self.ctrl.router
        if os.environ.get("PARROT_NO_MODEL_REFRESH") or not hasattr(router, "provider"):
            return
        todo = [pid for pid in router.configured() if model_cache.stale(pid)]

        def work():
            got = False
            for pid in todo:
                try:
                    models = router.provider(pid).list_models(timeout=12)
                except Exception as e:
                    log.info("model list for %s not refreshed: %s", pid, e)
                    continue
                if models:
                    model_cache.save(pid, models)
                    got = True
            if got:
                self._models_ready.emit()
        if todo:
            threading.Thread(target=work, daemon=True, name="model-lists").start()

    def _models_arrived(self):
        for c in self.cards.values():
            c._fill_models()
        self.refresh()

    def _set(self, key, value):
        self.settings.set(key, value)
        self.app.apply_settings()

    def refresh(self):
        router = self.ctrl.router
        self._fill_default_box(router)
        for c in self.cards.values():
            c.set_default(router.default_provider() == c.pid)
        self.app._refresh_tray()                             # the menu bar's provider switch follows
        self._fill_job_rows(router)
        self.voice_picker.reload()
        self.voice_row.set_description(self.voice_picker.describe() + ". Press ▶ to hear it.")
        n = sum(len(model_cache.get(pid)) for pid in router.configured())
        self.models_note.setText(f"{n} models found on your accounts. You can also type any model name."
                                 if n else "Pick a model for each job, or type any model name your account has.")
        for c in self.cards.values():
            c.refresh()


_ = (Qt, catalog)
