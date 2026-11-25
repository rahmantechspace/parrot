"""Usage: words dictated, AI requests and estimated cost per provider/model, with a 14-day chart."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QWidget

from parrot.backend.ai.models.catalog import SPECS
from parrot.frontend import theme
from parrot.frontend.pages.base import Page
from parrot.frontend.theme import p, qcolor
from parrot.frontend.widgets import Card, clear_layout, label


class Bars(QWidget):
    def __init__(self):
        super().__init__()
        self.data = []
        self.setMinimumHeight(140)

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, _):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = p()
        if not self.data:
            return
        vals = [w for _d, _c, w in self.data]
        top = max(vals) or 1
        n = len(self.data)
        w = self.width() / n
        base = self.height() - 22
        g.setFont(theme.font(10))
        for i, (day, _cost, words) in enumerate(self.data):
            h = (base - 8) * words / top
            r = QRectF(i * w + w * 0.18, base - h, w * 0.64, max(2, h))
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(qcolor(c.accent if i == n - 1 else c.accent, 1.0 if i == n - 1 else 0.45))
            g.drawRoundedRect(r, 3, 3)
            if i % 2 == (n - 1) % 2:
                g.setPen(qcolor(c.text3))
                g.drawText(QRectF(i * w - 6, base + 4, w + 12, 16), Qt.AlignmentFlag.AlignCenter, day[8:])


class UsagePage(Page):
    title = "Usage"
    subtitle = ("Costs are estimates from public prices; your provider's bill is the source of truth. Set a monthly "
                "budget under AI providers.")
    icon = "chart"

    def build(self):
        row = QHBoxLayout()
        row.setSpacing(12)
        self.tiles = {}
        for key, cap in (("today", "Today"), ("week", "Last 7 days"), ("month", "This month")):
            c = Card(padding=16, spacing=4)
            c.add(label(cap.upper(), "overline"))
            v = label("$0.00", "title")
            sub = label("", "callout")
            c.add(v)
            c.add(sub)
            self.tiles[key] = (v, sub)
            row.addWidget(c, 1)
        self.content.addLayout(row)
        chart = self.card("Words dictated, last 14 days")
        self.bars = Bars()
        chart.add(self.bars)
        self.providers = self.card("By provider (this month)")
        self.pgrid = QGridLayout()
        self.pgrid.setHorizontalSpacing(16)
        self.pgrid.setVerticalSpacing(6)
        self.providers.add(self.pgrid)
        self.models = self.card("By model (this month)")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(6)
        self.models.add(self.grid)
        self.refresh()

    def refresh(self):
        s = self.ctrl.usage.summary()
        budget = s.get("budget")
        for key, (v, sub) in self.tiles.items():
            d = s[key]
            v.setText(f"${d['cost']:.2f}")
            extra = f"{d['words']:,} words · {d['requests']:,} requests · {tokens(d['in'] + d['out'])} tokens"
            if key == "month" and budget:
                extra += f" · {d['cost'] / float(budget):.0%} of ${float(budget):.0f}"
            sub.setText(extra)
        self.bars.set_data(s["daily"])
        month = s["month"]
        clear_layout(self.pgrid)
        clear_layout(self.grid)
        provs = sorted(month["providers"].items(), key=lambda kv: -kv[1]["requests"])
        routes = sorted(month["routes"].items(), key=lambda kv: (-kv[1]["cost"], -kv[1]["requests"]))
        if not routes:
            self.pgrid.addWidget(label("No AI requests yet this month.", "callout"), 0, 0)
            self.grid.addWidget(label("No AI requests yet this month.", "callout"), 0, 0)
            return
        total_req = max(1, month["requests"])
        for i, h in enumerate(("Provider", "Requests", "Share", "Tokens in", "Tokens out", "Est. cost")):
            self.pgrid.addWidget(label(h.upper(), "overline"), 0, i)
        for r, (pid, row) in enumerate(provs, start=1):
            name = SPECS[pid].name if pid in SPECS else pid
            self.pgrid.addWidget(label(name + ("  · most used" if r == 1 and len(provs) > 1 else "")), r, 0)
            self.pgrid.addWidget(label(f"{row['requests']:,}", "body2"), r, 1)
            self.pgrid.addWidget(label(f"{row['requests'] / total_req:.0%}", "body2"), r, 2)
            self.pgrid.addWidget(label(tokens(row["in"]), "body2"), r, 3)
            self.pgrid.addWidget(label(tokens(row["out"]), "body2"), r, 4)
            self.pgrid.addWidget(label(f"${row['cost']:.3f}", "body2"), r, 5)
        self.pgrid.setColumnStretch(0, 1)
        for i, h in enumerate(("Provider · model", "Requests", "Errors", "Tokens", "Est. cost")):
            self.grid.addWidget(label(h.upper(), "overline"), 0, i)
        for r, (route, row) in enumerate(routes[:20], start=1):
            prov, _, model = route.partition(":")
            self.grid.addWidget(label(f"{prov} · {model}"), r, 0)
            self.grid.addWidget(label(f"{row['requests']:,}", "body2"), r, 1)
            self.grid.addWidget(label(str(row["errors"]), "body2"), r, 2)
            self.grid.addWidget(label(tokens(row["in"] + row["out"]), "body2"), r, 3)
            self.grid.addWidget(label(f"${row['cost']:.3f}", "body2"), r, 4)
        self.grid.setColumnStretch(0, 1)


def tokens(n: int) -> str:
    """12 · 3.4k · 1.2M"""
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M"
    if n >= 10_000:
        return f"{n / 1e3:.0f}k"
    if n >= 1_000:
        return f"{n / 1e3:.1f}k"
    return str(n)
