#!/usr/bin/env python3
"""
PC Cleaner: one-click junk cleaner for Linux (Arch, Debian/Ubuntu, Fedora, openSUSE, SteamOS, Bazzite).

Scan, see exactly what will go and how much space each thing frees, toggle
anything off, then clean everything with one button and one password prompt.

  pc-cleaner           open the app
  pc-cleaner --check   warn with a notification if a drive is almost full
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import cleaner_engine as eng  # noqa: E402

if "--check" in sys.argv:
    eng.low_space_check()
    sys.exit(0)

from PyQt6.QtCore import (  # noqa: E402
    Qt, QThread, pyqtSignal, QSettings, QTimer, QRectF, QSize, QUrl, QProcess,
    QPropertyAnimation, QVariantAnimation, QEasingCurve, pyqtProperty,
)
from PyQt6.QtGui import (  # noqa: E402
    QColor, QPainter, QFont, QFontMetrics, QPalette, QIcon, QDesktopServices,
)
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QCheckBox, QFrame, QScrollArea, QSizePolicy, QDialog,
    QMessageBox, QToolButton, QStackedWidget,
)

APP_NAME = "PC Cleaner"
APP_VERSION = "1.1.0"


# ───────────────────────────── theme ─────────────────────────────

class Theme:
    """Dark/light colours with the accent taken from your KDE accent colour."""

    def __init__(self, app):
        pal = app.palette()
        self.dark = pal.color(QPalette.ColorRole.Window).lightness() < 128
        accent = pal.color(QPalette.ColorRole.Highlight)
        h, s, l, _ = accent.getHslF()
        if self.dark and l < 0.55:
            accent = QColor.fromHslF(h, max(s, 0.55), 0.62)
        elif not self.dark and l > 0.55:
            accent = QColor.fromHslF(h, max(s, 0.55), 0.45)
        self.accent = accent.name()
        self.on_accent = "#16161c" if accent.lightnessF() > 0.6 else "#ffffff"
        if self.dark:
            self.bg, self.surface, self.surface2 = "#111116", "#1a1a22", "#23232d"
            self.border, self.text, self.muted = "#2c2c38", "#ececf2", "#8e8ea0"
        else:
            self.bg, self.surface, self.surface2 = "#f4f4f7", "#ffffff", "#eeeef3"
            self.border, self.text, self.muted = "#dddde6", "#1b1b22", "#6c6c7c"
        self.ok, self.err, self.warn = "#22c55e", "#ef4444", "#f59e0b"

    @staticmethod
    def rgba(color, alpha):
        c = QColor(color)
        return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"

    def usage_color(self, pct):
        return self.err if pct >= 85 else self.warn if pct >= 70 else self.ok

    def stylesheet(self):
        t = self
        return f"""
        QMainWindow, #root {{ background: {t.bg}; }}
        QWidget {{ color: {t.text}; font-size: 10pt; }}
        QLabel#title {{ font-size: 17pt; font-weight: 700; }}
        QLabel#muted {{ color: {t.muted}; }}
        QLabel#small {{ color: {t.muted}; font-size: 9pt; }}
        QLabel#sectionTitle {{ color: {t.muted}; font-size: 8.5pt; font-weight: 700; letter-spacing: 1px; }}
        QFrame#card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
        QFrame#cat {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
        QFrame#cat:hover {{ border-color: {t.rgba(t.accent, 0.55)}; }}
        QFrame#catHead {{ background: transparent; border: none; border-radius: 14px; }}
        QFrame#item {{ background: transparent; border: none; border-top: 1px solid {t.border}; border-radius: 0; }}
        QPushButton {{ background: {t.surface2}; border: 1px solid {t.border}; border-radius: 9px;
                       padding: 7px 14px; font-weight: 600; }}
        QPushButton:hover {{ border-color: {t.accent}; }}
        QPushButton:pressed {{ background: {t.rgba(t.accent, 0.18)}; }}
        QPushButton:disabled {{ color: {t.muted}; border-color: {t.border}; }}
        QPushButton#big {{ background: {t.accent}; color: {t.on_accent}; border: none; border-radius: 14px;
                           font-size: 13pt; font-weight: 700; padding: 14px; }}
        QPushButton#big:hover {{ background: {QColor(t.accent).lighter(110).name()}; }}
        QPushButton#big:disabled {{ background: {t.rgba(t.accent, 0.55)}; color: {t.on_accent}; }}
        QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 5px; }}
        QToolButton:hover {{ background: {t.surface2}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
        QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 3px; min-height: 30px; }}
        QScrollBar::handle:vertical:hover {{ background: {t.muted}; }}
        QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
            {{ background: none; height: 0; }}
        QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
                    padding: 5px; border-radius: 6px; }}
        QStatusBar {{ background: {t.bg}; color: {t.muted}; padding-left: 16px; }}
        """


THEME = None


# ───────────────────────────── small widgets ─────────────────────────────

def mix(a, b, f):
    a, b = QColor(a), QColor(b)
    return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                  int(a.blue() + (b.blue() - a.blue()) * f))


class Toggle(QCheckBox):
    """Switch-style checkbox with a sliding knob."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(140)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.anim.stop()
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def get_knob(self):
        return self._pos

    def set_knob(self, v):
        self._pos = v
        self.update()

    knob = pyqtProperty(float, get_knob, set_knob)

    def set_quiet(self, on):
        """Change state without emitting toggled."""
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self._pos = 1.0 if on else 0.0
        self.update()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        extra = fm.horizontalAdvance(self.text()) + 10 if self.text() else 0
        return QSize(40 + extra, 26)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = 20
        y = (self.height() - h) / 2
        track = QRectF(1, y, 36, h)
        c = mix(THEME.border, THEME.accent, self._pos)
        if not self.isEnabled():
            c.setAlphaF(0.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(track, h / 2, h / 2)
        knob = QColor("white")
        if not self.isEnabled():
            knob.setAlphaF(0.6)
        p.setBrush(knob)
        x = track.left() + 3 + (track.width() - h) * self._pos
        p.drawEllipse(QRectF(x, y + 3, h - 6, h - 6))
        if self.text():
            p.setPen(QColor(THEME.text))
            p.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class ElideLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = text
        self._refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._refresh()

    def _refresh(self):
        fm = QFontMetrics(self.font())
        shown = fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(10, self.width()))
        super().setText(shown)
        self.setToolTip(self._full if shown != self._full else "")


class SizeLabel(QLabel):
    """Shows a byte count and animates (counts up/down) when it changes."""

    def __init__(self, parent=None):
        super().__init__("—", parent)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setMinimumWidth(78)
        self.value = 0.0
        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._show)

    def _show(self, v):
        self.value = float(v)
        self.setText(eng.human(self.value))

    def animate_to(self, n, ms=650):
        self.anim.stop()
        self.anim.setDuration(ms)
        self.anim.setStartValue(float(self.value))
        self.anim.setEndValue(float(n))
        self.anim.start()

    def blank(self, text="—"):
        self.anim.stop()
        self.value = 0
        self.setText(text)


def icon_label(name, size=22, fallback="•"):
    lbl = QLabel()
    icon = QIcon.fromTheme(name)
    if not icon.isNull():
        lbl.setPixmap(icon.pixmap(size, size))
    else:
        lbl.setText(fallback)
    lbl.setFixedSize(size + 16, size + 16)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(f"background: {THEME.rgba(THEME.accent, 0.14)}; border-radius: 10px;"
                      f"color: {THEME.accent}; font-weight: 800;")
    return lbl


# ───────────────────────────── disk gauge ─────────────────────────────

class UsageBar(QWidget):
    """Bar that animates to a new fill level and keeps a faint 'before' marker."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(10)
        self._frac = 0.0
        self.before = None
        self.anim = QPropertyAnimation(self, b"frac", self)
        self.anim.setDuration(1100)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutCubic)

    def get_frac(self):
        return self._frac

    def set_frac(self, v):
        self._frac = v
        self.update()

    frac = pyqtProperty(float, get_frac, set_frac)

    def animate_to(self, f):
        self.anim.stop()
        self.anim.setStartValue(self._frac)
        self.anim.setEndValue(f)
        self.anim.start()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        rad = r.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(THEME.border))
        p.drawRoundedRect(r, rad, rad)
        if self.before is not None and self.before > self._frac:
            ghost = QColor(THEME.muted)
            ghost.setAlphaF(0.45)
            p.setBrush(ghost)
            p.drawRoundedRect(QRectF(0, 0, r.width() * self.before, r.height()), rad, rad)
        p.setBrush(QColor(THEME.usage_color(self._frac * 100)))
        w = max(r.height(), r.width() * self._frac)
        p.drawRoundedRect(QRectF(0, 0, w, r.height()), rad, rad)


class DriveCard(QFrame):
    def __init__(self, title, path):
        super().__init__()
        self.setObjectName("card")
        self.path = path
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("muted")
        self.amount = QLabel()
        self.amount.setObjectName("small")
        top.addWidget(t)
        top.addStretch(1)
        top.addWidget(self.amount)
        lay.addLayout(top)
        self.bar = UsageBar()
        lay.addWidget(self.bar)
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.was = QLabel()
        self.was.setObjectName("small")
        self.pct = QLabel()
        f = self.pct.font()
        f.setPointSizeF(18)
        f.setBold(True)
        self.pct.setFont(f)
        self.free = QLabel()
        self.free.setObjectName("small")
        bottom.addWidget(self.was, 0, Qt.AlignmentFlag.AlignBaseline)
        bottom.addWidget(self.pct, 0, Qt.AlignmentFlag.AlignBaseline)
        bottom.addStretch(1)
        bottom.addWidget(self.free, 0, Qt.AlignmentFlag.AlignBaseline)
        lay.addLayout(bottom)
        self.refresh(animate=False)

    def usage(self):
        return eng.drive_usage(self.path)

    def refresh(self, animate=True, before=None):
        used, total = self.usage()
        frac = used / total if total else 0
        pct = round(frac * 100)
        self.amount.setText(f"{eng.human(used)} / {eng.human(total)}")
        self.free.setText(f"{eng.human(total - used)} free")
        self.pct.setText(f"{pct}%")
        self.pct.setStyleSheet(f"color: {THEME.usage_color(pct)};")
        if before is not None:
            b_used, b_total = before
            b_pct = round(b_used / b_total * 100) if b_total else 0
            self.bar.before = b_used / b_total if b_total else None
            self.was.setText(f"<s>{b_pct}%</s> →")
        if animate:
            self.bar.animate_to(frac)
        else:
            self.bar.set_frac(frac)


# ───────────────────────────── category cards ─────────────────────────────

class ItemRow(QFrame):
    changed = pyqtSignal()

    def __init__(self, item, checked):
        super().__init__()
        self.item = item
        self.result = None
        self.gen = 0
        self.setObjectName("item")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(66, 10, 14, 10)
        lay.setSpacing(12)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(6)
        self.name = QLabel(item.name)
        f = self.name.font()
        f.setBold(True)
        self.name.setFont(f)
        name_row.addWidget(self.name)
        if item.risky:
            warn = QLabel("⚠")
            warn.setStyleSheet(f"color: {THEME.warn};")
            warn.setToolTip(item.risky)
            name_row.addWidget(warn)
        if item.needs_root:
            lock = QLabel("🔒")
            lock.setToolTip("Needs your password (asked once for everything)")
            lock.setStyleSheet("font-size: 8pt;")
            name_row.addWidget(lock)
        name_row.addStretch(1)
        mid.addLayout(name_row)
        self.note = ElideLabel(item.note)
        self.note.setObjectName("small")
        mid.addWidget(self.note)
        self.extra = QLabel()
        self.extra.setObjectName("small")
        self.extra.setWordWrap(True)
        self.extra.hide()
        mid.addWidget(self.extra)
        self.detail_box = QVBoxLayout()
        self.detail_box.setSpacing(1)
        mid.addLayout(self.detail_box)
        lay.addLayout(mid, 1)
        self.size = SizeLabel()
        lay.addWidget(self.size, 0, Qt.AlignmentFlag.AlignTop)
        self.toggle = Toggle()
        self.toggle.set_quiet(checked)
        self.toggle.toggled.connect(self.changed)
        lay.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignTop)

    def set_result(self, res):
        self.result = res
        while self.detail_box.count():
            w = self.detail_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        if res.hidden:        # doesn't apply to this PC: don't show it at all
            self.hide()
            self.toggle.set_quiet(False)
            return
        if not res.available:
            self.size.blank("n/a")
            self.toggle.setEnabled(False)
            self.extra.setText(res.reason)
            self.extra.show()
            self.setToolTip(res.reason)
            return
        self.toggle.setEnabled(True)
        self.size.animate_to(res.size)
        msgs = [m for m in (res.note, self.item.risky) if m]
        self.extra.setText("  ·  ".join(msgs))
        self.extra.setStyleSheet(f"color: {THEME.warn}; font-size: 9pt;" if msgs else "")
        self.extra.setVisible(bool(msgs))
        shown = [d for d in res.details if d[1] > 0 or "skipped" in d[0]][:6]
        for label, n in shown:
            line = QLabel(f"• {label}  —  {eng.human(n)}" if n else f"• {label}")
            line.setObjectName("small")
            self.detail_box.addWidget(line)
        more = len([d for d in res.details if d[1] > 0]) - len([d for d in shown if d[1] > 0])
        if more > 0:
            line = QLabel(f"• and {more} more")
            line.setObjectName("small")
            self.detail_box.addWidget(line)
        if not res.size and not res.note:
            line = QLabel("• Nothing to clean here")
            line.setObjectName("small")
            self.detail_box.addWidget(line)

    @property
    def active(self):
        return (self.toggle.isChecked() and self.result is not None and self.result.available
                and self.result.size > 0)

    def mark_result(self, freed, why=""):
        """Show what really happened, measured by scanning again after cleaning."""
        expected = self.result.size if self.result else 0
        gen = self.gen
        if why:
            text, color = "skipped", THEME.warn
        elif expected and freed <= max(expected * 0.05, 512 * 1024):
            text, color = "failed", THEME.err
            why = "Nothing was freed. The files may be in use or protected."
        elif expected and freed < expected * 0.8:
            text, color = f"✓ {eng.human(freed)} of {eng.human(expected)}", THEME.warn
            why = "Only part of it could be removed (files in use or recreated)."
        else:
            text, color = f"✓ {eng.human(freed)}", THEME.ok
        self.size.animate_to(max(0, expected - freed), 700)

        def finish():
            if self.gen != gen:   # a new scan started meanwhile: don't paint over it
                return
            self.size.setText(text)
            self.size.setStyleSheet(f"color: {color}; font-weight: 700;")
            self.size.setToolTip(why)
        QTimer.singleShot(720, finish)


class ClickFrame(QFrame):
    clicked = pyqtSignal()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class CategoryCard(QFrame):
    changed = pyqtSignal()

    def __init__(self, cid, title, icon, items, settings):
        super().__init__()
        self.cid = cid
        self.setObjectName("cat")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = ClickFrame()
        head.setObjectName("catHead")
        head.setCursor(Qt.CursorShape.PointingHandCursor)
        head.clicked.connect(self.toggle_open)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)
        self.chev = QLabel("›")
        self.chev.setFixedWidth(12)
        self.chev.setStyleSheet(f"color: {THEME.muted}; font-size: 15pt; font-weight: 700;")
        hl.addWidget(self.chev)
        hl.addWidget(icon_label(icon, 22, title[0]))
        mid = QVBoxLayout()
        mid.setSpacing(1)
        name = QLabel(title)
        f = name.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.1)
        name.setFont(f)
        self.sub = QLabel()
        self.sub.setObjectName("small")
        mid.addWidget(name)
        mid.addWidget(self.sub)
        hl.addLayout(mid, 1)
        self.size = SizeLabel()
        fs = self.size.font()
        fs.setBold(True)
        fs.setPointSizeF(fs.pointSizeF() * 1.1)
        self.size.setFont(fs)
        hl.addWidget(self.size)
        self.toggle = Toggle()
        self.toggle.toggled.connect(self._toggle_all)
        hl.addWidget(self.toggle)
        outer.addWidget(head)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 4)
        bl.setSpacing(0)
        self.rows = []
        for it in items:
            on = settings.value(f"item/{it.id}", it.default_on, type=bool)
            row = ItemRow(it, on)
            row.changed.connect(self._row_changed)
            bl.addWidget(row)
            self.rows.append(row)
        outer.addWidget(self.body)
        self.body.setMaximumHeight(0)
        self.open = False
        self.anim = QPropertyAnimation(self.body, b"maximumHeight", self)
        self.anim.setDuration(260)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._sync_toggle()
        self._update_sub()

    def toggle_open(self):
        self.open = not self.open
        self.chev.setText("⌄" if self.open else "›")
        self.anim.stop()
        self.anim.setStartValue(self.body.maximumHeight() if self.body.maximumHeight() < 5000
                                else self.body.sizeHint().height())
        self.anim.setEndValue(self.body.sizeHint().height() if self.open else 0)
        if self.open:
            self.anim.finished.connect(self._unlock)
        self.anim.start()

    def _unlock(self):
        try:
            self.anim.finished.disconnect(self._unlock)
        except TypeError:
            pass
        if self.open:
            self.body.setMaximumHeight(16777215)

    def _toggle_all(self, on):
        for r in self.rows:
            if r.toggle.isEnabled():
                r.toggle.set_quiet(on)
        self._row_changed(sync=False)

    def _row_changed(self, *_a, sync=True):
        if sync:
            self._sync_toggle()
        self._update_size()
        self.changed.emit()

    def _sync_toggle(self):
        self.toggle.set_quiet(any(r.toggle.isChecked() and r.toggle.isEnabled() for r in self.rows))

    def _update_sub(self):
        n = len(self.rows)
        names = ", ".join(r.item.name.split(" (")[0].lower() for r in self.rows[:3])
        self.sub.setText(f"{n} item{'s' if n > 1 else ''} · {names}")

    def _update_size(self):
        if all(r.result is None for r in self.rows):
            return
        self.size.animate_to(sum(r.result.size for r in self.rows if r.active), 450)

    def scanned(self):
        shown = [r for r in self.rows if r.result and not r.result.hidden]
        avail = [r for r in shown if r.result.available]
        self.setVisible(bool(shown))
        self._sync_toggle()
        self._update_size()
        total = sum(r.result.size for r in avail)
        sel = sum(r.result.size for r in self.rows if r.active)
        where = sorted({drive_name(r.item.location) for r in avail if r.result.size})
        bits = [f"{len(avail)} of {len(shown)} found" if len(shown) > 1 else "1 item"]
        if where:
            bits.append("frees space on " + " and ".join(where))
        if total > sel:
            bits.append(f"{eng.human(total - sel)} left unticked")
        self.sub.setText(" · ".join(bits))

    def reset(self):
        for r in self.rows:
            r.gen += 1
            r.show()
            r.result = None
            r.size.setToolTip("")
            r.size.blank()
            r.size.setStyleSheet("")
            r.toggle.setEnabled(True)
        self.size.blank()
        self.size.setStyleSheet("")
        self.toggle.setEnabled(True)
        self.setVisible(True)
        self._update_sub()


ROOT_MP = None
HOME_MP = None


def drive_name(path):
    mp = eng.mount_point(path if os.path.exists(path) else os.path.dirname(path))
    if mp == ROOT_MP:
        return "/"
    if mp == HOME_MP:
        return "home"
    return mp


# ───────────────────────────── workers ─────────────────────────────

class ScanWorker(QThread):
    item_done = pyqtSignal(str, object)

    def __init__(self, items):
        super().__init__()
        self.items = items

    def run(self):
        for it in self.items:
            try:
                res = it.scan()
            except Exception as e:  # never let one scanner break the scan
                res = eng.ScanResult(available=False, reason=f"Couldn't scan: {e}")
            self.item_done.emit(it.id, res)
            self.msleep(120)  # small pause so you can watch the results arrive


class CleanWorker(QThread):
    """Cleans the user-level items, then re-scans every cleaned item to measure what was freed."""
    item_done = pyqtSignal(str, object, str)   # id, bytes freed, reason it was skipped/failed

    def __init__(self, rows, root_status):
        super().__init__()
        self.rows = rows
        self.root_status = root_status        # id -> reason string if the root part didn't run

    def run(self):
        for r in self.rows:
            why = ""
            if r.item.needs_root:
                why = self.root_status.get(r.item.id, "")
            else:
                try:
                    r.item.clean_user(r.result)
                except Exception as e:
                    why = f"Error: {e}"
            freed = 0
            if not why or why.startswith("Error"):
                try:
                    after = r.item.scan()
                    freed = max(0, r.result.size - (after.size if after.available else 0))
                except Exception:
                    freed = 0
                if freed:
                    why = ""
            self.item_done.emit(r.item.id, freed, why)
            self.msleep(200)


class BigFilesWorker(QThread):
    done = pyqtSignal(list)

    def __init__(self, roots):
        super().__init__()
        self.roots = roots
        self.cancel = False

    def run(self):
        self.done.emit(eng.find_big_files(self.roots, stop=lambda: self.cancel))


# ───────────────────────────── big files view ─────────────────────────────

class BigFilesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Big files")
        self.resize(720, 560)
        self.setStyleSheet(f"QDialog {{ background: {THEME.bg}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        t = QLabel("What's eating your space")
        t.setObjectName("title")
        lay.addWidget(t)
        self.info = QLabel("Looking for files over 300 MB in your home folder…")
        self.info.setObjectName("muted")
        lay.addWidget(self.info)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        holder = QWidget()
        self.list = QVBoxLayout(holder)
        self.list.setSpacing(6)
        self.list.addStretch(1)
        self.scroll.setWidget(holder)
        lay.addWidget(self.scroll, 1)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        roots = [eng.HOME] + [lib for lib in eng.steam_libraries()
                              if not lib.startswith(eng.HOME + os.sep)]
        self.worker = BigFilesWorker(roots)
        self.worker.done.connect(self.show_files)
        self.worker.start()

    def show_files(self, files):
        if not files:
            self.info.setText("No files over 300 MB. Nice and tidy.")
            return
        total = sum(s for _, s, _ in files)
        self.info.setText(f"{len(files)} big files · {eng.human(total)} total · biggest first. "
                          "Moving to trash is safe: you can restore from there.")
        top = files[0][1]
        for path, size, mtime in files:
            self.list.insertWidget(self.list.count() - 1, self._row(path, size, mtime, top))

    def _row(self, path, size, mtime, top):
        row = QFrame()
        row.setObjectName("card")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(12, 8, 8, 8)
        mid = QVBoxLayout()
        mid.setSpacing(3)
        name = ElideLabel(os.path.basename(path))
        f = name.font()
        f.setBold(True)
        name.setFont(f)
        folder = os.path.dirname(path)
        sub = ElideLabel(f"{eng.pretty_lib(folder)}"
                         f"  ·  {time.strftime('%d %b %Y', time.localtime(mtime))}")
        sub.setObjectName("small")
        bar = UsageBar()
        bar.setFixedHeight(5)
        bar.set_frac(size / top)
        mid.addWidget(name)
        mid.addWidget(sub)
        mid.addWidget(bar)
        hl.addLayout(mid, 1)
        sz = QLabel(eng.human(size))
        sz.setStyleSheet("font-weight: 700;")
        hl.addWidget(sz)
        open_btn = QToolButton()
        open_btn.setIcon(QIcon.fromTheme("document-open-folder"))
        open_btn.setText("Show")
        open_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        trash_btn = QToolButton()
        trash_btn.setIcon(QIcon.fromTheme("user-trash"))
        trash_btn.setText("Trash")
        trash_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        def do_trash():
            if QMessageBox.question(self, "Move to trash?",
                                    f"Move {os.path.basename(path)} ({eng.human(size)}) to the trash?") \
                    != QMessageBox.StandardButton.Yes:
                return
            if eng.move_to_trash(path):
                row.setEnabled(False)
                sz.setText("in trash")
            else:
                QMessageBox.warning(self, "Couldn't move it", "That file couldn't be moved to the trash.")
        trash_btn.clicked.connect(do_trash)
        hl.addWidget(open_btn)
        hl.addWidget(trash_btn)
        return row

    def done(self, result):
        # Runs for Esc, the close button and accept/reject alike.
        self.worker.cancel = True
        self.worker.wait(3000)
        super().done(result)


# ───────────────────────────── main window ─────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("pc-cleaner", "pc-cleaner")
        self.state = "idle"
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("edit-clear-all", QIcon.fromTheme("user-trash")))
        self.resize(780, 860)
        self.setMinimumSize(560, 600)

        central = QWidget()
        central.setObjectName("root")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(14)
        scroll.setWidget(page)
        outer.addWidget(scroll)

        # Header
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        self.last = QLabel()
        self.last.setObjectName("muted")
        titles.addWidget(title)
        titles.addWidget(self.last)
        head.addLayout(titles)
        head.addStretch(1)
        big = QPushButton(QIcon.fromTheme("view-statistics"), "Find big files")
        big.setCursor(Qt.CursorShape.PointingHandCursor)
        big.clicked.connect(lambda: BigFilesDialog(self).exec())
        head.addWidget(big, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(head)
        self._update_last()

        # Drive gauges
        global ROOT_MP, HOME_MP
        ROOT_MP = eng.mount_point("/")
        HOME_MP = eng.mount_point(eng.HOME)
        drives = QHBoxLayout()
        drives.setSpacing(12)
        self.drive_cards = [DriveCard("System ( / )", "/")]
        if HOME_MP != ROOT_MP:
            self.drive_cards.append(DriveCard("Home", eng.HOME))
        for c in self.drive_cards:
            drives.addWidget(c)
        root.addLayout(drives)

        # Report (after cleaning)
        self.report = QFrame()
        self.report.setObjectName("card")
        self.report.setStyleSheet(f"QFrame#card {{ background: {THEME.rgba(THEME.ok, 0.12)};"
                                  f" border: 1px solid {THEME.rgba(THEME.ok, 0.45)}; border-radius: 14px; }}")
        rl = QVBoxLayout(self.report)
        rl.setContentsMargins(18, 14, 18, 14)
        rl.setSpacing(6)
        self.rep_title = QLabel()
        rf = self.rep_title.font()
        rf.setPointSizeF(15)
        rf.setBold(True)
        self.rep_title.setFont(rf)
        self.rep_title.setStyleSheet(f"color: {THEME.ok};")
        self.rep_body = QLabel()
        self.rep_body.setWordWrap(True)
        self.rep_body.setTextFormat(Qt.TextFormat.RichText)
        again = QPushButton(QIcon.fromTheme("view-refresh"), "Scan again")
        again.setCursor(Qt.CursorShape.PointingHandCursor)
        again.clicked.connect(self.reset)
        rl.addWidget(self.rep_title)
        rl.addWidget(self.rep_body)
        rl.addWidget(again, 0, Qt.AlignmentFlag.AlignLeft)
        self.report.hide()
        root.addWidget(self.report)

        # Big button
        self.button = QPushButton()
        self.button.setObjectName("big")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setMinimumHeight(56)
        self.button.clicked.connect(self.on_button)
        root.addWidget(self.button)

        # Categories
        lbl = QLabel("WHAT GETS CLEANED  ·  click a category to see inside")
        lbl.setObjectName("sectionTitle")
        root.addWidget(lbl)
        self.cards = []
        self.rows = {}
        for cid, ctitle, icon, items in eng.CATEGORIES:
            card = CategoryCard(cid, ctitle, icon, items, self.settings)
            card.changed.connect(self.selection_changed)
            root.addWidget(card)
            self.cards.append(card)
            for r in card.rows:
                self.rows[r.item.id] = r
        foot = QLabel("🔒 = needs your password (asked once)   ⚠ = check before cleaning. "
                      "Nothing in your documents, photos or game installs is touched.")
        foot.setObjectName("small")
        foot.setWordWrap(True)
        root.addWidget(foot)
        root.addStretch(1)

        self.setCentralWidget(central)
        self.set_button("Scan for junk", "edit-find")

    # ---------- helpers ----------
    def set_button(self, text, icon=None, enabled=True):
        self.button.setText("  " + text)
        self.button.setIcon(QIcon.fromTheme(icon) if icon else QIcon())
        self.button.setEnabled(enabled)

    def _update_last(self):
        ts = self.settings.value("last_clean", 0, type=float)
        if not ts:
            self.last.setText("Never cleaned with PC Cleaner")
            return
        days = (time.time() - ts) / 86400
        when = ("just now" if days < 0.01 else "today" if days < 1 else
                "yesterday" if days < 2 else f"{int(days)} days ago")
        freed = self.settings.value("last_freed", 0, type=float)
        self.last.setText(f"Last clean: {when} · freed {eng.human(freed)}")

    def selected_rows(self):
        return [r for r in self.rows.values() if r.active]

    def selection_changed(self):
        for r in self.rows.values():
            self.settings.setValue(f"item/{r.item.id}", r.toggle.isChecked())
        if self.state == "scanned":
            total = sum(r.result.size for r in self.selected_rows())
            if total:
                self.set_button(f"Clean {eng.human(total)}", "edit-clear-all")
            else:
                self.set_button("Nothing to clean · scan again", "view-refresh")

    # ---------- flow ----------
    def on_button(self):
        if self.state == "idle":
            self.start_scan()
        elif self.state == "scanned":
            if self.selected_rows():
                self.start_clean()
            else:
                self.reset()

    def start_scan(self):
        self.state = "scanning"
        self.found = 0
        items = [r.item for r in self.rows.values()]
        self.scan_total = len(items)
        self.scan_count = 0
        self.set_button(f"Scanning…  0 / {self.scan_total}", "edit-find", enabled=False)
        self.scanner = ScanWorker(items)
        self.scanner.item_done.connect(self.on_scanned)
        self.scanner.finished.connect(self.scan_finished)
        self.scanner.start()

    def on_scanned(self, iid, res):
        row = self.rows[iid]
        row.set_result(res)
        self.scan_count += 1
        self.found += res.size if res.available else 0
        self.set_button(f"Scanning…  {self.scan_count} / {self.scan_total}  ·  found {eng.human(self.found)}",
                        "edit-find", enabled=False)
        for card in self.cards:
            if row in card.rows:
                card._update_size()

    def scan_finished(self):
        self.state = "scanned"
        for card in self.cards:
            card.scanned()
        self.selection_changed()

    def start_clean(self):
        rows = self.selected_rows()
        if not rows:
            return
        risky = [r for r in rows if r.item.risky]
        if risky:
            msg = "\n".join(f"• {r.item.name}: {r.item.risky}" for r in risky)
            if QMessageBox.question(self, "Double-check", f"You ticked:\n\n{msg}\n\nClean anyway?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self.state = "cleaning"
        for r in self.rows.values():
            r.toggle.setEnabled(False)
        for card in self.cards:
            card.toggle.setEnabled(False)
        self.set_button("Cleaning…", "edit-clear-all", enabled=False)
        self.before = {c: c.usage() for c in self.drive_cards}
        self.clean_rows = rows
        self.root_rows = [r for r in rows if r.item.needs_root]
        self.results = {}
        self.root_status = {}
        if self.root_rows:
            self.run_root()
        else:
            self.run_cleaner()

    def run_root(self):
        jobs = [(r.item.id, r.item.root_commands(r.result)) for r in self.root_rows]
        self.set_button("Waiting for your password…", "dialog-password", enabled=False)
        self._root_done = False
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.finished.connect(self.root_finished)
        self.proc.errorOccurred.connect(self._root_error)
        self.proc.start("pkexec", ["/bin/bash", "-c", eng.root_script(jobs)])

    def _root_error(self, err):
        if err == QProcess.ProcessError.FailedToStart:   # pkexec missing; finished won't fire
            self.root_finished(-1, None)

    def root_finished(self, code, _status):
        if self._root_done:
            return
        self._root_done = True
        out = bytes(self.proc.readAll()).decode(errors="replace") if code != -1 else ""
        status = eng.parse_root_output(out)
        why_all = {-1: "pkexec isn't installed (install polkit)",
                   126: "You cancelled the password prompt",
                   127: "Not authorized: wrong password, or no password prompt is running"}.get(code, "")
        for r in self.root_rows:
            if why_all:
                self.root_status[r.item.id] = why_all
            elif status.get(r.item.id) is False:
                self.root_status[r.item.id] = ""   # failed: the re-scan will show nothing was freed
        self.set_button("Cleaning…", "edit-clear-all", enabled=False)
        self.run_cleaner()

    def run_cleaner(self):
        self.cleaner = CleanWorker(self.clean_rows, self.root_status)
        self.cleaner.item_done.connect(self.on_cleaned)
        self.cleaner.finished.connect(self.clean_finished)
        self.cleaner.start()

    def on_cleaned(self, iid, freed, why):
        self.results[iid] = (int(freed), why)
        self.rows[iid].mark_result(int(freed), why)
        self.refresh_drives()

    def refresh_drives(self):
        for c in self.drive_cards:
            c.refresh(before=self.before[c])

    def clean_finished(self):
        self.state = "done"
        self.refresh_drives()
        freed_of = {i: f for i, (f, _w) in self.results.items()}
        done_rows = [r for r in self.clean_rows if freed_of.get(r.item.id, 0) > 0]
        problems = [r for r in self.clean_rows if freed_of.get(r.item.id, 0) == 0]
        freed = sum(freed_of.values())
        if freed:
            self.rep_title.setText(f"✓  Freed {eng.human(freed)}")
            self.rep_title.setStyleSheet(f"color: {THEME.ok};")
        else:
            self.rep_title.setText("Nothing could be freed")
            self.rep_title.setStyleSheet(f"color: {THEME.warn};")
        lines = []
        for c in self.drive_cards:
            b_used, total = self.before[c]
            used, _ = c.usage()
            title = c.findChild(QLabel).text()
            lines.append(f"<b>{title}</b>: {round(b_used / total * 100) if total else 0}% → "
                         f"{round(used / total * 100) if total else 0}% full · "
                         f"free space {eng.human(total - b_used)} → <b>{eng.human(total - used)}</b>")
        names = {cid: t for cid, t, _i, _it in eng.CATEGORIES}
        cats = [f"{names[card.cid]} {eng.human(sum(freed_of.get(r.item.id, 0) for r in card.rows))}"
                for card in self.cards if any(r in done_rows for r in card.rows)]
        if cats:
            lines.append(" · ".join(cats))
        for r in problems:
            why = self.results.get(r.item.id, (0, ""))[1] or "nothing was freed (files in use or protected)"
            lines.append(f"<span style='color:{THEME.warn}'>{r.item.name}: {why}</span>")
        lines.append(f"<span style='color:{THEME.muted}'>Your documents, photos and game installs "
                     "weren't touched.</span>")
        self.rep_body.setText("<br>".join(lines))
        for card in self.cards:
            if any(r in done_rows for r in card.rows) and not any(r in problems for r in card.rows):
                card.size.anim.stop()
                card.size.setText("✓ cleaned")
                card.size.setStyleSheet(f"color: {THEME.ok}; font-weight: 700;")
                card.toggle.setEnabled(False)
        self.report.show()
        self.button.hide()
        self.settings.setValue("last_clean", time.time())
        self.settings.setValue("last_freed", freed)
        self._update_last()

    def closeEvent(self, e):
        if self.state == "cleaning":
            QMessageBox.information(self, APP_NAME, "Cleaning is still running. Wait a moment for it to finish.")
            e.ignore()
            return
        if self.state == "scanning":
            self.scanner.wait(5000)
        e.accept()

    def reset(self):
        self.report.hide()
        self.button.show()
        for c in self.drive_cards:
            c.bar.before = None
            c.was.setText("")
            c.refresh(animate=False)
        for card in self.cards:
            card.reset()
        self.state = "idle"
        self.start_scan()


def main():
    global THEME
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setDesktopFileName("pc-cleaner")
    THEME = Theme(app)
    app.setStyle("Fusion")
    app.setStyleSheet(THEME.stylesheet())
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
