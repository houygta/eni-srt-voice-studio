import asyncio
import os
import sys
import tempfile
from typing import List, Optional

from PySide6.QtCore import (
    QPropertyAnimation,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
    Property,
)
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from srt_tts_engine import (
    VOICES,
    SrtCue,
    ai_prepare_cues,
    build_timeline_audio,
    local_prepare_cues,
    ms_to_ts,
    parse_srt,
    synthesize_all_cues,
)


DARK_QSS = """
QMainWindow {
    background-color: #0b0f19;
}
QWidget {
    color: #e2e8f0;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Khmer OS Battambang", sans-serif;
    font-size: 13px;
}
QFrame#Card {
    background-color: rgba(20, 27, 45, 0.92);
    border: 1px solid rgba(99, 102, 241, 0.25);
    border-radius: 14px;
}
QFrame#DropZone {
    background-color: rgba(15, 23, 42, 0.85);
    border: 2px dashed rgba(56, 189, 248, 0.45);
    border-radius: 12px;
}
QFrame#DropZone:hover {
    border-color: #38bdf8;
    background-color: rgba(30, 41, 59, 0.9);
}
QPushButton {
    background-color: #1e293b;
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #38bdf8;
}
QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366f1, stop:1 #06b6d4);
    border: none;
    color: #ffffff;
    font-size: 14px;
    padding: 10px 20px;
    border-radius: 10px;
}
QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #818cf8, stop:1 #22d3ee);
}
QPushButton#PrimaryBtn:disabled {
    background: #334155;
    color: #64748b;
}
QComboBox {
    background-color: #0f172a;
    border: 1px solid rgba(148, 163, 184, 0.3);
    border-radius: 8px;
    padding: 6px 10px;
}
QProgressBar {
    background-color: #0f172a;
    border: 1px solid rgba(99, 102, 241, 0.3);
    border-radius: 7px;
    text-align: center;
    height: 14px;
    font-size: 11px;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6366f1, stop:0.5 #38bdf8, stop:1 #10b981);
    border-radius: 6px;
}
QTableWidget {
    background-color: #0b1120;
    alternate-background-color: #0f172a;
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 10px;
    gridline-color: rgba(148, 163, 184, 0.08);
    selection-background-color: rgba(56, 189, 248, 0.22);
    selection-color: #f8fafc;
}
QHeaderView::section {
    background-color: #162033;
    color: #94a3b8;
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid rgba(148, 163, 184, 0.15);
    font-weight: 600;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #0b0f19;
    width: 8px;
    height: 8px;
    border-radius: 4px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:hover {
    background: #475569;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0px;
    height: 0px;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #1e293b;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38bdf8;
    width: 14px;
    height: 14px;
    margin: -4px 0;
    border-radius: 7px;
}
"""


class PulseDot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._pulse = 0.4
        self._color = QColor("#10b981")
        self._anim = QPropertyAnimation(self, b"pulse")
        self._anim.setDuration(1100)
        self._anim.setStartValue(0.3)
        self._anim.setEndValue(1.0)
        self._anim.setLoopCount(-1)

    def get_pulse(self) -> float:
        return self._pulse

    def set_pulse(self, val: float):
        self._pulse = val
        self.update()

    pulse = Property(float, get_pulse, set_pulse)

    def set_active(self, active: bool, color: str = "#38bdf8"):
        self._color = QColor(color)
        if active:
            self._anim.start()
        else:
            self._anim.stop()
            self._pulse = 0.85
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        glow = QColor(self._color)
        glow.setAlphaF(0.25 * self._pulse)
        p.setBrush(glow)
        p.setPen(Qt.NoPen)
        p.drawEllipse(1, 1, 14, 14)
        p.setBrush(self._color)
        p.drawEllipse(4, 4, 8, 8)


class TimelineWidget(QWidget):
    seek_requested = Signal(int)  # ms
    cue_clicked = Signal(int)     # cue index
    cue_edited = Signal(int)      # cue index (start/end changed)
    cue_play_req = Signal(int)    # cue index
    cue_voice_req = Signal(int, str)  # cue index, voice
    cue_delete_req = Signal(int)  # cue index

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cues: List[SrtCue] = []
        self.total_ms: int = 10000
        self.playhead_ms: int = 0
        self.px_per_sec: float = 40.0
        self.setMinimumHeight(110)
        self.setMouseTracking(True)
        self._drag_idx: int = -1
        self._drag_mode: str = ""  # "move" | "left" | "right"
        self._drag_start_x: float = 0.0
        self._orig_start_ms: int = 0
        self._orig_end_ms: int = 0

    def set_cues(self, cues: List[SrtCue]):
        self.cues = cues
        self.total_ms = max([c.end_ms for c in cues], default=10000) + 2000
        self._update_width()
        self.update()

    def set_zoom(self, px_per_sec: float):
        self.px_per_sec = max(12.0, min(160.0, px_per_sec))
        self._update_width()
        self.update()

    def set_playhead(self, ms: int):
        self.playhead_ms = max(0, ms)
        self.update()

    def _update_width(self):
        w = max(700, int((self.total_ms / 1000.0) * self.px_per_sec) + 40)
        self.setMinimumWidth(w)

    def _hit_test(self, x: float, y: float):
        if y < 26:
            return -1, ""
        for idx, c in enumerate(self.cues):
            x1 = (c.start_ms / 1000.0) * self.px_per_sec
            x2 = max(x1 + 8, (c.end_ms / 1000.0) * self.px_per_sec)
            if x1 - 4 <= x <= x2 + 4:
                if abs(x - x1) <= 6:
                    return idx, "left"
                if abs(x - x2) <= 6:
                    return idx, "right"
                return idx, "move"
        return -1, ""

    def mousePressEvent(self, event):
        x, y = event.position().x(), event.position().y()
        idx, mode = self._hit_test(x, y)
        if event.button() == Qt.RightButton and idx >= 0:
            menu = QMenu(self)
            act_play = menu.addAction("▶ ស្តាប់ឃ្លានេះ")
            act_f = menu.addAction("👩 ប្តូរទៅ ស្រីមុំ (F)")
            act_m = menu.addAction("👨 ប្តូរទៅ ពិសិដ្ឋ (M)")
            menu.addSeparator()
            act_del = menu.addAction("🗑 លុបឃ្លានេះ")
            chosen = menu.exec(event.globalPosition().toPoint())
            if chosen == act_play:
                self.cue_play_req.emit(idx)
            elif chosen == act_f:
                self.cue_voice_req.emit(idx, "km-KH-SreymomNeural")
            elif chosen == act_m:
                self.cue_voice_req.emit(idx, "km-KH-PisethNeural")
            elif chosen == act_del:
                self.cue_delete_req.emit(idx)
            return

        if event.button() == Qt.LeftButton:
            if idx >= 0:
                self._drag_idx = idx
                self._drag_mode = mode
                self._drag_start_x = x
                self._orig_start_ms = self.cues[idx].start_ms
                self._orig_end_ms = self.cues[idx].end_ms
                self.cue_clicked.emit(idx)
            else:
                ms = int((x / self.px_per_sec) * 1000.0)
                ms = max(0, min(self.total_ms, ms))
                self.seek_requested.emit(ms)

    def mouseMoveEvent(self, event):
        x, y = event.position().x(), event.position().y()
        if self._drag_idx >= 0:
            delta_ms = int(((x - self._drag_start_x) / self.px_per_sec) * 1000.0)
            c = self.cues[self._drag_idx]
            if self._drag_mode == "move":
                dur = self._orig_end_ms - self._orig_start_ms
                new_start = max(0, self._orig_start_ms + delta_ms)
                c.start_ms = new_start
                c.end_ms = new_start + dur
            elif self._drag_mode == "left":
                c.start_ms = max(0, min(self._orig_end_ms - 200, self._orig_start_ms + delta_ms))
            elif self._drag_mode == "right":
                c.end_ms = max(self._orig_start_ms + 200, self._orig_end_ms + delta_ms)
            self.total_ms = max([cue.end_ms for cue in self.cues], default=10000) + 2000
            self.update()
            return

        idx, mode = self._hit_test(x, y)
        if mode in ("left", "right"):
            self.setCursor(Qt.SizeHorCursor)
        elif mode == "move":
            self.setCursor(Qt.OpenHandCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        if self._drag_idx >= 0:
            idx = self._drag_idx
            self._drag_idx = -1
            self._drag_mode = ""
            self.cue_edited.emit(idx)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # Background
        p.fillRect(0, 0, w, h, QColor("#090d16"))

        # Ruler
        p.fillRect(0, 0, w, 24, QColor("#111827"))
        p.setPen(QPen(QColor("#334155"), 1))
        p.drawLine(0, 24, w, 24)

        # Only paint the visible horizontal region (huge SRTs => millions of px)
        vis = event.rect()
        vis_l, vis_r = vis.left() - 80, vis.right() + 80
        step_s = 1 if self.px_per_sec >= 50 else (2 if self.px_per_sec >= 25 else 5)
        max_s = int(self.total_ms / 1000) + 1
        first_s = max(0, int(vis_l / self.px_per_sec) // step_s * step_s)
        last_s = min(max_s, int(vis_r / self.px_per_sec) + 1)
        p.setFont(QFont("SF Mono", 9))
        for s in range(first_s, last_s, step_s):
            x = int(s * self.px_per_sec)
            p.setPen(QPen(QColor("#334155"), 1))
            p.drawLine(x, 16, x, 24)
            p.setPen(QColor("#94a3b8"))
            p.drawText(x + 3, 14, f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}" if s >= 3600 else f"{s//60:02d}:{s%60:02d}")

        # Cues track
        track_y = 34
        track_h = h - 46
        for c in self.cues:
            x1 = (c.start_ms / 1000.0) * self.px_per_sec
            x2 = max(x1 + 6, (c.end_ms / 1000.0) * self.px_per_sec)
            if x2 < vis_l or x1 > vis_r:
                continue
            rect = QRectF(x1, track_y, x2 - x1, track_h)

            is_female = "Sreymom" in c.voice
            base_col = QColor("#ec4899") if is_female else QColor("#06b6d4")
            if c.status == "done":
                base_col.setAlpha(190)
                border_col = QColor("#10b981")
            elif c.status == "synthesizing":
                base_col.setAlpha(230)
                border_col = QColor("#facc15")
            elif c.status == "error":
                base_col = QColor("#ef4444")
                border_col = QColor("#fca5a5")
            else:
                base_col.setAlpha(110)
                border_col = base_col

            p.setBrush(base_col)
            p.setPen(QPen(border_col, 1.5))
            p.drawRoundedRect(rect, 5, 5)

            if rect.width() > 28:
                p.setPen(QColor("#ffffff"))
                p.drawText(rect.adjusted(4, 4, -4, -4), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, f"#{c.index} {c.text[:22]}")

        # Playhead
        px = (self.playhead_ms / 1000.0) * self.px_per_sec
        p.setPen(QPen(QColor("#f43f5e"), 2))
        p.drawLine(int(px), 0, int(px), h)


class SynthesisWorker(QThread):
    progress = Signal(int, int, int)  # done, total, cue_index
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, cues: List[SrtCue], cues_dir: str, output_path: str, rate: str, pitch: str, auto_fit: bool, max_atempo: float = 1.45):
        super().__init__()
        self.cues = cues
        self.cues_dir = cues_dir
        self.output_path = output_path
        self.rate = rate
        self.pitch = pitch
        self.auto_fit = auto_fit
        self.max_atempo = max_atempo
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            def _on_prog(done, total, cue):
                self.progress.emit(done, total, cue.index)

            asyncio.run(
                synthesize_all_cues(
                    self.cues,
                    self.cues_dir,
                    rate=self.rate,
                    pitch=self.pitch,
                    concurrency=4,
                    progress_cb=_on_prog,
                    cancel_check=lambda: self._cancelled,
                )
            )
            if self._cancelled:
                self.failed.emit("បានបោះបង់ដំណើរការ។")
                return
            out = build_timeline_audio(self.cues, self.output_path, auto_fit_speed=self.auto_fit, max_atempo=self.max_atempo)
            self.finished_ok.emit(out)
        except Exception as ex:
            self.failed.emit(str(ex))


class PreviewCueWorker(QThread):
    ready = Signal(object)  # SrtCue
    failed = Signal(str)

    def __init__(self, cue: SrtCue, cues_dir: str, rate: str, pitch: str):
        super().__init__()
        self.cue = cue
        self.cues_dir = cues_dir
        self.rate = rate
        self.pitch = pitch

    def run(self):
        try:
            os.makedirs(self.cues_dir, exist_ok=True)
            asyncio.run(
                synthesize_all_cues(
                    [self.cue],
                    self.cues_dir,
                    rate=self.rate,
                    pitch=self.pitch,
                    concurrency=1,
                )
            )
            if self.cue.audio_path and os.path.exists(self.cue.audio_path):
                self.ready.emit(self.cue)
            else:
                self.failed.emit("មិនអាចបង្កើតសំឡេងសាកល្បងសម្រាប់ឃ្លានេះបានទេ។")
        except Exception as ex:
            self.failed.emit(str(ex))


class AiPrepareWorker(QThread):
    progress = Signal(int, int)
    finished_ok = Signal()
    failed = Signal(str)

    def __init__(self, cues: List[SrtCue], provider: str, api_key: str):
        super().__init__()
        self.cues = cues
        self.provider = provider
        self.api_key = api_key

    def run(self):
        try:
            if self.provider == "local":
                local_prepare_cues(self.cues, progress_cb=self.progress.emit)
            else:
                ai_prepare_cues(self.cues, self.provider, self.api_key, progress_cb=self.progress.emit)
            self.finished_ok.emit()
        except Exception as ex:
            self.failed.emit(str(ex))


class PreviewCueWorker(QThread):
    ready = Signal(object)  # SrtCue
    failed = Signal(str)

    def __init__(self, cue: SrtCue, cues_dir: str, rate: str, pitch: str):
        super().__init__()
        self.cue = cue
        self.cues_dir = cues_dir
        self.rate = rate
        self.pitch = pitch

    def run(self):
        try:
            os.makedirs(self.cues_dir, exist_ok=True)
            asyncio.run(
                synthesize_all_cues(
                    [self.cue],
                    self.cues_dir,
                    rate=self.rate,
                    pitch=self.pitch,
                    concurrency=1,
                )
            )
            if self.cue.audio_path and os.path.exists(self.cue.audio_path):
                self.ready.emit(self.cue)
            else:
                self.failed.emit("មិនអាចបង្កើតសំឡេងសាកល្បងសម្រាប់ឃ្លានេះបានទេ។")
        except Exception as ex:
            self.failed.emit(str(ex))


class SrtTtsWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ENI SRT → Voice Studio (ពិសិដ្ឋ & ស្រីមុំ)")
        self.resize(1120, 780)
        self.setAcceptDrops(True)

        self.srt_path: Optional[str] = None
        self.output_dir: str = os.path.expanduser("~/Desktop")
        self.cues: List[SrtCue] = []
        self.cues_dir: str = tempfile.mkdtemp(prefix="eni_srt_tts_")
        self.final_audio_path: Optional[str] = None
        self._playing_cue_offset_ms: int = 0
        self.worker: Optional[SynthesisWorker] = None

        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.positionChanged.connect(self._on_player_pos)
        self.player.durationChanged.connect(self._on_player_dur)
        self.player.errorOccurred.connect(lambda err, msg: print(f"[Player Error] {err}: {msg}", flush=True))

        self._build_ui()

    def closeEvent(self, event):
        for w_name in ("worker", "ai_worker", "preview_worker"):
            w = getattr(self, w_name, None)
            if w is not None and w.isRunning():
                if hasattr(w, "cancel"):
                    w.cancel()
                w.quit()
                w.wait(1500)
        super().closeEvent(event)

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(18, 16, 18, 16)
        main.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("🎙️ ENI SRT → Voice Studio")
        title.setStyleSheet("font-size: 20px; font-weight: 700; color: #f8fafc;")
        self.pulse_dot = PulseDot()
        self.status_lbl = QLabel("រួចរាល់ — សូមទម្លាក់ ឬជ្រើសរើសឯកសារ .srt")
        self.status_lbl.setStyleSheet("color: #94a3b8; font-weight: 500;")
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.pulse_dot)
        hdr.addWidget(self.status_lbl)
        self.btn_license = QPushButton("🔐 License")
        self.btn_license.clicked.connect(self._open_license_dialog)
        hdr.addWidget(self.btn_license)
        main.addLayout(hdr)

        # Compact Toolbar Card (Row 1: I/O + Voice + Format + Generate)
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_lay = QVBoxLayout(ctrl_card)
        ctrl_lay.setContentsMargins(12, 10, 12, 10)
        ctrl_lay.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.btn_browse_srt = QPushButton("📄 ជ្រើសរើស SRT")
        self.btn_browse_srt.clicked.connect(self._pick_srt)
        self.btn_browse_out = QPushButton("📁 Output")
        self.btn_browse_out.clicked.connect(self._pick_output_dir)
        self.btn_open_out = QPushButton("↗ បើក")
        self.btn_open_out.clicked.connect(self._open_output_dir)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems([
            "Auto (ស្រី & ប្រុស តាម SRT)",
            "Sreymom (ស្រីមុំសុទ្ធ - Female)",
            "Piseth (ពិសិដ្ឋសុទ្ធ - Male)",
        ])
        self.voice_combo.currentIndexChanged.connect(self._apply_voice_to_cues)

        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["MP3", "WAV"])
        self.fmt_combo.setMinimumWidth(82)

        self.btn_generate = QPushButton("បង្កើតសំឡេង")
        self.btn_generate.setObjectName("PrimaryBtn")
        self.btn_generate.setMinimumWidth(140)
        self.btn_generate.clicked.connect(self._start_synthesis)
        self.btn_cancel = QPushButton("បោះបង់")
        self.btn_cancel.setStyleSheet("background-color: #7f1d1d; border-color: #ef4444; color: #fecaca;")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_synthesis)

        row1.addWidget(self.btn_browse_srt)
        row1.addWidget(self.btn_browse_out)
        row1.addWidget(self.btn_open_out)
        row1.addWidget(self.voice_combo, 1)
        row1.addWidget(self.fmt_combo)
        row1.addWidget(self.btn_generate)
        row1.addWidget(self.btn_cancel)
        ctrl_lay.addLayout(row1)

        # Row 2: Rate + Pitch + AutoFit + AI Smart Dub
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.rate_lbl = QLabel("Rate: +0%")
        self.rate_slider = QSlider(Qt.Horizontal)
        self.rate_slider.setRange(-30, 50)
        self.rate_slider.setValue(0)
        self.rate_slider.setFixedWidth(90)
        self.rate_slider.valueChanged.connect(lambda v: self.rate_lbl.setText(f"Rate: {v:+d}%"))

        self.pitch_lbl = QLabel("Pitch: +0Hz")
        self.pitch_slider = QSlider(Qt.Horizontal)
        self.pitch_slider.setRange(-20, 20)
        self.pitch_slider.setValue(0)
        self.pitch_slider.setFixedWidth(85)
        self.pitch_slider.valueChanged.connect(lambda v: self.pitch_lbl.setText(f"Pitch: {v:+d}Hz"))

        self.chk_autofit = QCheckBox("Auto-Fit")
        self.chk_autofit.setChecked(True)
        self.autofit_spin = QDoubleSpinBox()
        self.autofit_spin.setRange(1.10, 2.50)
        self.autofit_spin.setSingleStep(0.05)
        self.autofit_spin.setValue(1.45)
        self.autofit_spin.setSuffix("x")
        self.autofit_spin.setFixedWidth(72)
        self.chk_autofit.toggled.connect(self.autofit_spin.setEnabled)

        self.ai_provider = QComboBox()
        self.ai_provider.addItems(["Local (Free)", "Gemini", "Claude"])
        self.ai_provider.currentIndexChanged.connect(self._on_ai_provider_changed)

        self.ai_key_input = QLineEdit()
        self.ai_key_input.setEchoMode(QLineEdit.Password)
        self.ai_key_input.setPlaceholderText("API Key (មិនបាច់សម្រាប់ Local)...")
        self.ai_key_input.setEnabled(False)
        self.ai_key_input.setStyleSheet("background:#0f172a; border:1px solid rgba(148,163,184,0.3); border-radius:8px; padding:5px 8px;")

        self.btn_ai_prep = QPushButton("✨ AI សម្រួលពាក្យនិយាយ")
        self.btn_ai_prep.clicked.connect(self._start_ai_prepare)

        row2.addWidget(self.rate_lbl)
        row2.addWidget(self.rate_slider)
        row2.addWidget(self.pitch_lbl)
        row2.addWidget(self.pitch_slider)
        row2.addWidget(self.chk_autofit)
        row2.addWidget(self.autofit_spin)
        row2.addWidget(self.ai_provider)
        row2.addWidget(self.ai_key_input, 1)
        row2.addWidget(self.btn_ai_prep)
        ctrl_lay.addLayout(row2)
        main.addWidget(ctrl_card)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setValue(0)
        main.addWidget(self.progress_bar)

        # Timeline Preview Card
        tl_card = QFrame()
        tl_card.setObjectName("Card")
        tl_lay = QVBoxLayout(tl_card)
        tl_lay.setContentsMargins(12, 10, 12, 10)

        tl_hdr = QHBoxLayout()
        tl_hdr.addWidget(QLabel("🎞️ Timeline Preview"))
        self.btn_play = QPushButton("▶ Play Timeline")
        self.btn_play.setEnabled(False)
        self.btn_play.clicked.connect(self._toggle_play)
        self.btn_stop = QPushButton("⏹ Stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_play)
        self.time_lbl = QLabel("00:00:00.000 / 00:00:00.000")
        self.time_lbl.setStyleSheet("font-family: 'SF Mono', monospace; color: #38bdf8;")

        zoom_lbl = QLabel("Zoom:")
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(12, 140)
        self.zoom_slider.setValue(40)
        self.zoom_slider.setFixedWidth(120)
        self.zoom_slider.valueChanged.connect(lambda v: self.timeline.set_zoom(float(v)))

        tl_hdr.addWidget(self.btn_play)
        tl_hdr.addWidget(self.btn_stop)
        tl_hdr.addWidget(self.time_lbl)
        tl_hdr.addStretch()
        tl_hdr.addWidget(zoom_lbl)
        tl_hdr.addWidget(self.zoom_slider)
        tl_lay.addLayout(tl_hdr)

        self.timeline = TimelineWidget()
        self.timeline.seek_requested.connect(self._seek_ms)
        self.timeline.cue_clicked.connect(self._select_table_row)
        self.timeline.cue_edited.connect(self._on_timeline_cue_edited)
        self.timeline.cue_play_req.connect(lambda idx: self._play_single_cue(self.cues[idx]) if 0 <= idx < len(self.cues) else None)
        self.timeline.cue_voice_req.connect(self._on_timeline_voice_req)
        self.timeline.cue_delete_req.connect(self._on_timeline_delete_req)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.timeline)
        scroll.setFixedHeight(128)
        scroll.setStyleSheet("QScrollArea { border: none; background: #090d16; border-radius: 8px; }")
        tl_lay.addWidget(scroll)
        main.addWidget(tl_card)

        # Cues Table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["#", "ពេលវេលា (Time)", "អត្ថបទ (Text)", "សំឡេង (Voice)", "ស្ថានភាព", "ស្តាប់"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 45)
        self.table.setColumnWidth(1, 175)
        self.table.setColumnWidth(3, 140)
        self.table.setColumnWidth(4, 95)
        self.table.setColumnWidth(5, 65)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.cellClicked.connect(self._on_table_cell_clicked)
        main.addWidget(self.table, 1)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.toLocalFile().lower().endswith(".srt"):
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent):
        for u in event.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith(".srt"):
                self._load_srt(p)
                break

    def _pick_srt(self):
        p, _ = QFileDialog.getOpenFileName(self, "ជ្រើសរើសឯកសារ SRT", os.path.expanduser("~/Desktop"), "SRT Files (*.srt)")
        if p:
            self._load_srt(p)

    def _pick_output_dir(self):
        d = QFileDialog.getExistingDirectory(self, "ជ្រើសរើស Output Folder", self.output_dir)
        if d:
            self.output_dir = d
            self.status_lbl.setText(f"Output: {os.path.basename(d)}")

    def _open_output_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.output_dir))

    def _open_license_dialog(self):
        import license_manager
        from main import LicenseDialog
        _, msg, _ = license_manager.check_license_active()
        LicenseDialog(msg).exec()

    def _load_srt(self, path: str):
        print(f"[SRT Loaded] {path}", flush=True)
        self.srt_path = path
        self.btn_browse_srt.setText(f"📄 {os.path.basename(path)[:22]}")
        self.cues = parse_srt(path)
        self._apply_voice_to_cues()
        self.timeline.set_cues(self.cues)
        self._populate_table()
        self.status_lbl.setText(f"បានផ្ទុក {len(self.cues)} ឃ្លា")
        self.pulse_dot.set_active(False, "#10b981")

    def _apply_voice_to_cues(self):
        mode = self.voice_combo.currentIndex()
        if mode == 0:
            # Auto: only use explicit tags in SRT; do NOT guess gender from plain text
            if self.srt_path:
                parsed = parse_srt(self.srt_path)
                for c, p in zip(self.cues, parsed):
                    c.voice = p.voice
        elif mode == 1:
            for c in self.cues:
                c.voice = "km-KH-SreymomNeural"
        else:
            for c in self.cues:
                c.voice = "km-KH-PisethNeural"
        self._populate_table()
        self.timeline.update()

    LITE_TABLE_THRESHOLD = 800

    def _populate_table(self):
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        self.table.clearContents()
        self.table.setRowCount(len(self.cues))
        lite = len(self.cues) > self.LITE_TABLE_THRESHOLD
        if lite:
            # Lite mode for huge SRTs: plain items (no per-row widgets). Click voice/▶ cells.
            for r, c in enumerate(self.cues):
                it_idx = QTableWidgetItem(str(c.index))
                it_idx.setFlags(it_idx.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 0, it_idx)
                it_time = QTableWidgetItem(f"{ms_to_ts(c.start_ms)} → {ms_to_ts(c.end_ms)}")
                it_time.setFlags(it_time.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 1, it_time)
                self.table.setItem(r, 2, QTableWidgetItem(c.text))
                it_v = QTableWidgetItem("ស្រីមុំ (F)" if "Sreymom" in c.voice else "ពិសិដ្ឋ (M)")
                it_v.setFlags(it_v.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 3, it_v)
                it_st = QTableWidgetItem(c.status)
                it_st.setFlags(it_st.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 4, it_st)
                it_p = QTableWidgetItem("▶")
                it_p.setTextAlignment(Qt.AlignCenter)
                it_p.setFlags(it_p.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 5, it_p)
            self.table.setUpdatesEnabled(True)
            self.table.blockSignals(False)
            self.status_lbl.setText(f"Lite mode: {len(self.cues):,} ឃ្លា (ចុចជួរ 'សំឡេង' ដើម្បីប្តូរ, ចុច ▶ ដើម្បីស្តាប់)")
            return
        for r, c in enumerate(self.cues):
            it_idx = QTableWidgetItem(str(c.index))
            it_idx.setFlags(it_idx.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 0, it_idx)

            it_time = QTableWidgetItem(f"{ms_to_ts(c.start_ms)} → {ms_to_ts(c.end_ms)}")
            it_time.setFlags(it_time.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 1, it_time)

            self.table.setItem(r, 2, QTableWidgetItem(c.text))

            v_box = QComboBox()
            v_box.addItems(["ស្រីមុំ (F)", "ពិសិដ្ឋ (M)"])
            v_box.setCurrentIndex(0 if "Sreymom" in c.voice else 1)
            v_box.currentIndexChanged.connect(lambda idx, row=r: self._on_row_voice_changed(row, idx))
            self.table.setCellWidget(r, 3, v_box)

            it_st = QTableWidgetItem(c.status)
            it_st.setFlags(it_st.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 4, it_st)

            btn = QPushButton("▶")
            btn.setEnabled(True)
            btn.clicked.connect(lambda _, cue=c: self._play_single_cue(cue))
            self.table.setCellWidget(r, 5, btn)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)

    def _on_table_cell_clicked(self, row: int, col: int):
        if len(self.cues) <= self.LITE_TABLE_THRESHOLD or not (0 <= row < len(self.cues)):
            return
        c = self.cues[row]
        if col == 3:
            c.voice = "km-KH-PisethNeural" if "Sreymom" in c.voice else "km-KH-SreymomNeural"
            self.table.item(row, 3).setText("ស្រីមុំ (F)" if "Sreymom" in c.voice else "ពិសិដ្ឋ (M)")
            self.timeline.update()
        elif col == 5:
            self._play_single_cue(c)

    def _on_table_item_changed(self, item: QTableWidgetItem):
        if item.column() == 2:
            r = item.row()
            if 0 <= r < len(self.cues):
                self.cues[r].text = item.text().strip()
                self.timeline.update()

    def _on_row_voice_changed(self, row: int, idx: int):
        if 0 <= row < len(self.cues):
            self.cues[row].voice = "km-KH-SreymomNeural" if idx == 0 else "km-KH-PisethNeural"
            self.timeline.update()

    def _on_timeline_cue_edited(self, idx: int):
        if 0 <= idx < len(self.cues):
            c = self.cues[idx]
            print(f"[Timeline Edit] Cue #{c.index}: {ms_to_ts(c.start_ms)} -> {ms_to_ts(c.end_ms)}", flush=True)
            self.table.blockSignals(True)
            self.table.setItem(idx, 1, QTableWidgetItem(f"{ms_to_ts(c.start_ms)} → {ms_to_ts(c.end_ms)}"))
            self.table.blockSignals(False)

    def _on_timeline_voice_req(self, idx: int, voice: str):
        if 0 <= idx < len(self.cues):
            self.cues[idx].voice = voice
            self._populate_table()
            self.timeline.update()

    def _on_timeline_delete_req(self, idx: int):
        if 0 <= idx < len(self.cues):
            self.cues.pop(idx)
            self.timeline.set_cues(self.cues)
            self._populate_table()

    def _on_ai_provider_changed(self, idx: int):
        self.ai_key_input.setEnabled(idx != 0)

    def _start_ai_prepare(self):
        if not self.cues:
            QMessageBox.warning(self, "ការជូនដំណឹង", "សូមជ្រើសរើសឯកសារ .srt ជាមុនសិន!")
            return
        idx = self.ai_provider.currentIndex()
        provider = "local" if idx == 0 else ("gemini" if idx == 1 else "claude")
        key = self.ai_key_input.text().strip()
        if provider != "local" and not key:
            QMessageBox.warning(self, "ការជូនដំណឹង", "សូមបញ្ចូល Gemini ឬ Claude API Key ជាមុនសិន!")
            return
        self.btn_ai_prep.setEnabled(False)
        self.pulse_dot.set_active(True, "#a855f7")
        self.status_lbl.setText("🤖 AI កំពុងសម្រួលពាក្យ និងចាប់ភេទប្រុស/ស្រី...")
        self.progress_bar.setMaximum(len(self.cues))
        self.progress_bar.setValue(0)

        print(f"[AI Prepare] Starting provider={provider} for {len(self.cues)} cues", flush=True)
        self.ai_worker = AiPrepareWorker(self.cues, provider, key)
        self.ai_worker.progress.connect(lambda d, t: self.progress_bar.setValue(d))
        self.ai_worker.finished_ok.connect(self._on_ai_finished)
        self.ai_worker.failed.connect(self._on_ai_failed)
        self.ai_worker.start()

    def _on_ai_finished(self):
        self.btn_ai_prep.setEnabled(True)
        self.pulse_dot.set_active(False, "#10b981")
        self.status_lbl.setText("✅ AI សម្រួលពាក្យ និងបែងចែកប្រុស/ស្រីរួចរាល់!")
        self._populate_table()
        self.timeline.update()

    def _on_ai_failed(self, err: str):
        self.btn_ai_prep.setEnabled(True)
        self.pulse_dot.set_active(False, "#ef4444")
        self.status_lbl.setText("❌ AI បរាជ័យ")
        QMessageBox.critical(self, "AI Error", err)

    def _select_table_row(self, idx: int):
        if 0 <= idx < self.table.rowCount():
            self.table.selectRow(idx)
            self.table.scrollToItem(self.table.item(idx, 0))

    def _start_synthesis(self):
        if not self.cues or not self.srt_path:
            QMessageBox.warning(self, "ការជូនដំណឹង", "សូមជ្រើសរើសឯកសារ .srt ជាមុនសិន!")
            return
        base = os.path.splitext(os.path.basename(self.srt_path))[0]
        ext = self.fmt_combo.currentText().lower()
        out_path = os.path.join(self.output_dir, f"{base}_voice.{ext}")
        rate = f"{self.rate_slider.value():+d}%"
        pitch = f"{self.pitch_slider.value():+d}Hz"

        self.btn_generate.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)
        self.progress_bar.setMaximum(len(self.cues))
        self.progress_bar.setValue(0)
        self.pulse_dot.set_active(True, "#38bdf8")
        self.status_lbl.setText("កំពុងបម្លែងសំឡេង...")

        self.worker = SynthesisWorker(
            self.cues, self.cues_dir, out_path, rate, pitch, self.chk_autofit.isChecked(), self.autofit_spin.value()
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_ok.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _cancel_synthesis(self):
        if self.worker:
            self.worker.cancel()
            self.status_lbl.setText("កំពុងបោះបង់...")

    def _on_progress(self, done: int, total: int, cue_idx: int):
        print(f"[TTS] {done}/{total} | Cue #{cue_idx}", flush=True)
        self.progress_bar.setValue(done)
        self.status_lbl.setText(f"កំពុងបម្លែង {done}/{total} ឃ្លា...")
        self.timeline.update()

    def _on_finished(self, out_path: str):
        print(f"[Export Done] {out_path}", flush=True)
        self.final_audio_path = out_path
        self.btn_generate.setEnabled(True)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(False)
        self.btn_play.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.pulse_dot.set_active(False, "#10b981")
        self.status_lbl.setText(f"✅ រួចរាល់! {os.path.basename(out_path)}")
        self._populate_table()
        self.timeline.update()
        self._playing_cue_offset_ms = 0
        self.player.setSource(QUrl.fromLocalFile(out_path))

    def _on_failed(self, err: str):
        self.btn_generate.setEnabled(True)
        self.btn_cancel.setVisible(False)
        self.btn_cancel.setEnabled(False)
        self.pulse_dot.set_active(False, "#ef4444")
        self.status_lbl.setText("❌ បរាជ័យ")
        QMessageBox.critical(self, "កំហុស", err)

    def _play_single_cue(self, cue: SrtCue):
        if cue.audio_path and os.path.exists(cue.audio_path):
            # Toggle stop if this exact cue is already playing
            if (
                self.player.playbackState() == QMediaPlayer.PlayingState
                and self.player.source().toLocalFile() == cue.audio_path
            ):
                self.player.stop()
                self.status_lbl.setText(f"⏹ បានឈប់ឃ្លា #{cue.index}")
                return
            self._playing_cue_offset_ms = cue.start_ms
            self.timeline.set_playhead(cue.start_ms)
            self.player.setSource(QUrl.fromLocalFile(cue.audio_path))
            self.player.setPosition(0)
            self.player.play()
            self.status_lbl.setText(f"▶ កំពុងចាក់ឃ្លា #{cue.index} (ចុចម្តងទៀតដើម្បីឈប់)")
            return
        # On-demand instant preview before full export
        self.status_lbl.setText(f"⏳ កំពុងបង្កើតសំឡេងសាកល្បងឃ្លា #{cue.index}...")
        self.pulse_dot.set_active(True, "#38bdf8")
        rate = f"{self.rate_slider.value():+d}%"
        pitch = f"{self.pitch_slider.value():+d}Hz"
        self.preview_worker = PreviewCueWorker(cue, self.cues_dir, rate, pitch)
        self.preview_worker.ready.connect(self._on_preview_ready)
        self.preview_worker.failed.connect(self._on_ai_failed)
        self.preview_worker.start()

    def _on_preview_ready(self, cue: SrtCue):
        self.pulse_dot.set_active(False, "#10b981")
        self.status_lbl.setText(f"▶ កំពុងចាក់ឃ្លា #{cue.index}")
        self._playing_cue_offset_ms = cue.start_ms
        self.timeline.set_playhead(cue.start_ms)
        self.timeline.update()
        self.player.setSource(QUrl.fromLocalFile(cue.audio_path))
        self.player.play()

    def _toggle_play(self):
        self._playing_cue_offset_ms = 0
        if self.final_audio_path and self.player.source().toLocalFile() != self.final_audio_path:
            self.player.setSource(QUrl.fromLocalFile(self.final_audio_path))
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            self.btn_play.setText("▶ Play Timeline")
        else:
            if self.player.position() >= max(1, self.player.duration() - 50):
                self.player.setPosition(0)
            self.player.play()
            self.btn_play.setText("⏸ Pause")

    def _stop_play(self):
        self.player.stop()
        self.btn_play.setText("▶ Play Timeline")
        self.timeline.set_playhead(0)

    def _seek_ms(self, ms: int):
        self.timeline.set_playhead(ms)
        if self.player.isSeekable():
            self.player.setPosition(ms)

    def _on_player_pos(self, pos: int):
        self.timeline.set_playhead(self._playing_cue_offset_ms + pos)
        dur = self.player.duration()
        self.time_lbl.setText(f"{ms_to_ts(self._playing_cue_offset_ms + pos)} / {ms_to_ts(dur)}")

    def _on_player_dur(self, dur: int):
        self.time_lbl.setText(f"{ms_to_ts(self.player.position())} / {ms_to_ts(dur)}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    win = SrtTtsWindow()
    win.show()
    sys.exit(app.exec())
