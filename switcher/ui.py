"""PySide6 Broadcast Video Switcher GUI with Multiview, Preview/Program, T-Bar, PiP, and OBS Outputs."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
except Exception:
    QOpenGLWidget = None  # type: ignore

from .compositor import SwitcherEngine
from .devices import (
    CameraInfo,
    MonitorInfo,
    NDISourceInfo,
    WindowInfo,
    list_camera_resolutions,
    list_cameras,
    list_monitors,
    list_ndi_sources,
    list_windows,
)
from .hwaccel import detect_hw_capabilities
from .sources import (
    CameraSource,
    DisplaySource,
    ImageSource,
    NDIInputSource,
    TestPatternSource,
    VideoFileSource,
    VideoSource,
    WindowSource,
)


DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0b0e14;
    color: #e2e8f0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 12px;
}
QFrame#TopBar, QFrame#ControlDeck, QFrame#ChannelCard {
    background-color: #131823;
    border: 1px solid #202838;
    border-radius: 10px;
}
QFrame#PipGroup {
    background-color: #0e121b;
    border: 1px solid #1d2536;
    border-radius: 8px;
}
QPushButton, QToolButton {
    background-color: #1c2333;
    color: #e2e8f0;
    border: 1px solid #2c364d;
    border-radius: 7px;
    padding: 5px 11px;
    font-weight: 600;
}
QPushButton:hover, QToolButton:hover {
    background-color: #252f44;
    border-color: #445375;
    color: #ffffff;
}
QPushButton:pressed, QToolButton:pressed {
    background-color: #161c29;
}
QPushButton#AddInputBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2563eb, stop:1 #1d4ed8);
    border: 1px solid #60a5fa;
    color: #ffffff;
    border-radius: 7px;
    padding: 4px 12px;
}
QPushButton#AddInputBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3b82f6, stop:1 #2563eb);
}
QPushButton#CutBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #263044, stop:1 #1b2232);
    border: 1px solid #475569;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.6px;
    padding: 9px 14px;
    border-radius: 8px;
}
QPushButton#CutBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #33415c, stop:1 #252f44);
    border-color: #64748b;
}
QPushButton#AutoBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2563eb, stop:1 #1d4ed8);
    border: 1px solid #60a5fa;
    color: #ffffff;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.6px;
    padding: 9px 14px;
    border-radius: 8px;
}
QPushButton#AutoBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3b82f6, stop:1 #2563eb);
}
QPushButton#FtbBtn {
    border-radius: 7px;
    padding: 6px 10px;
}
QPushButton#FtbBtn:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #dc2626, stop:1 #b91c1c);
    border-color: #f87171;
    color: #ffffff;
}
QComboBox, QSpinBox, QLineEdit#ChannelLabelEdit {
    background-color: #0d1119;
    color: #e2e8f0;
    border: 1px solid #263044;
    border-radius: 6px;
    padding: 4px 8px;
}
QLineEdit#ChannelLabelEdit {
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
}
QComboBox:hover, QSpinBox:hover, QLineEdit#ChannelLabelEdit:hover {
    border-color: #3b4b6b;
}
QComboBox:focus, QSpinBox:focus, QLineEdit#ChannelLabelEdit:focus {
    border-color: #3b82f6;
}
QComboBox:disabled {
    color: #64748b;
    background-color: #0b0e14;
    border-color: #1b2230;
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}
QComboBox QAbstractItemView {
    background-color: #131823;
    color: #e2e8f0;
    border: 1px solid #2c364d;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
    outline: 0;
}
QCheckBox {
    spacing: 6px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 4px;
    border: 1px solid #3b4760;
    background-color: #0d1119;
}
QCheckBox::indicator:hover {
    border-color: #60a5fa;
}
QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #60a5fa;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #1e2636;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3b82f6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #e2e8f0;
    border: 2px solid #3b82f6;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}
QSlider::groove:vertical {
    width: 10px;
    background: #1e2636;
    border-radius: 5px;
    border: 1px solid #293347;
}
QSlider::handle:vertical {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fbbf24, stop:1 #d97706);
    border: 1px solid #fde68a;
    height: 22px;
    margin: 0 -6px;
    border-radius: 5px;
}
QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background: #2b354b;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #3f4e6e;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


def _find_asset(filename: str) -> Optional[Path]:
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / filename)
    candidates.append(Path(__file__).resolve().parent.parent / "assets" / filename)
    candidates.append(Path.cwd() / "assets" / filename)
    for p in candidates:
        if p.is_file():
            return p
    return None


def _load_app_icon() -> QIcon:
    for name in ("logo.ico", "logo.png"):
        p = _find_asset(name)
        if p is not None:
            return QIcon(str(p))
    return QIcon()


def bgr_to_qimage(frame: np.ndarray) -> QImage:
    """Convert contiguous BGR numpy array to QImage safely."""
    h, w = frame.shape[:2]
    arr = np.ascontiguousarray(frame)
    return QImage(arr.data, w, h, w * 3, QImage.Format.Format_BGR888).copy()


def bgr_to_qpixmap(frame: np.ndarray) -> QPixmap:
    """Convert BGR numpy array directly to QPixmap without an intermediate QImage copy."""
    h, w = frame.shape[:2]
    arr = np.ascontiguousarray(frame)
    img = QImage(arr.data, w, h, w * 3, QImage.Format.Format_BGR888)
    return QPixmap.fromImage(img)


_USE_OPENGL_CANVAS = (
    QOpenGLWidget is not None and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
)
_CanvasBase = QOpenGLWidget if _USE_OPENGL_CANVAS else QWidget


class VideoCanvas(_CanvasBase):
    """Aspect-ratio preserving video display widget with GPU OpenGL rendering when available."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, badge_text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        if _USE_OPENGL_CANVAS and hasattr(self, "setUpdateBehavior"):
            self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.NoPartialUpdate)
        self._pixmap: Optional[QPixmap] = None
        self._border_color = QColor("#2a303d")
        self._border_width = 2
        self._badge_text = badge_text
        self._tally_text = ""
        self._tally_color = QColor("#2a303d")
        self.setMinimumSize(100, 64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_frame(self, frame_bgr: np.ndarray) -> None:
        fh, fw = frame_bgr.shape[:2]
        vw = max(16, self.width())
        vh = max(16, self.height())
        scale = min(vw / fw, vh / fh)
        nw = max(1, int(round(fw * scale)))
        nh = max(1, int(round(fh * scale)))
        if nw != fw or nh != fh:
            interp = cv2.INTER_AREA if (nw < fw or nh < fh) else cv2.INTER_LINEAR
            frame_bgr = cv2.resize(frame_bgr, (nw, nh), interpolation=interp)
        self._pixmap = bgr_to_qpixmap(frame_bgr)
        self.update()

    def set_tally(self, border_hex: str, tally_text: str = "", width: int = 3) -> None:
        if (
            self._border_color.name().lower() == border_hex.lower()
            and self._tally_text == tally_text
            and self._border_width == width
        ):
            return
        self._border_color = QColor(border_hex)
        self._tally_color = QColor(border_hex)
        self._tally_text = tally_text
        self._border_width = width
        self.update()

    def set_badge(self, text: str) -> None:
        if self._badge_text == text:
            return
        self._badge_text = text
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = self.rect()
        radius = 7 if self._border_width > 0 else 0

        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect.adjusted(0, 0, -1, -1), radius, radius)
        painter.save()
        if radius > 0:
            painter.setClipPath(clip_path)
        painter.fillRect(rect, QColor("#07090d"))

        if self._pixmap is not None and not self._pixmap.isNull():
            pw = self._pixmap.width()
            ph = self._pixmap.height()
            if abs(pw - rect.width()) <= 2 and ph <= rect.height() + 2 or abs(ph - rect.height()) <= 2 and pw <= rect.width() + 2:
                x = (rect.width() - pw) // 2
                y = (rect.height() - ph) // 2
                painter.drawPixmap(x, y, self._pixmap)
            else:
                scaled = self._pixmap.scaled(
                    rect.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
                x = (rect.width() - scaled.width()) // 2
                y = (rect.height() - scaled.height()) // 2
                painter.drawPixmap(x, y, scaled)
        painter.restore()

        # Rounded tally border
        if self._border_width > 0:
            pen = painter.pen()
            pen.setColor(self._border_color)
            pen.setWidth(self._border_width)
            painter.setPen(pen)
            half = self._border_width // 2
            painter.drawRoundedRect(rect.adjusted(half, half, -half - 1, -half - 1), radius, radius)

        # Overlay frosted-dark pills (exact fontMetrics measurement + eliding)
        fm = painter.fontMetrics()
        tally_w = 0
        if self._tally_text:
            tally_text_w = fm.horizontalAdvance(self._tally_text)
            tally_w = max(46, tally_text_w + 18)
            tally_rect = rect.adjusted(rect.width() - tally_w - 8, 8, -8, -(rect.height() - 30))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._tally_color)
            painter.drawRoundedRect(tally_rect, 5, 5)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(tally_rect, Qt.AlignmentFlag.AlignCenter, self._tally_text)

        if self._badge_text:
            reserved_right = (tally_w + 14) if tally_w else 8
            max_badge_w = max(40, rect.width() - 8 - reserved_right)
            elided = fm.elidedText(self._badge_text, Qt.TextElideMode.ElideRight, max(20, max_badge_w - 14))
            badge_w = min(max_badge_w, fm.horizontalAdvance(elided) + 14)
            badge_rect = rect.adjusted(8, 8, -(rect.width() - 8 - badge_w), -(rect.height() - 30))
            painter.setPen(QColor(255, 255, 255, 28))
            painter.setBrush(QColor(10, 14, 22, 210))
            painter.drawRoundedRect(badge_rect, 5, 5)
            painter.setPen(QColor("#f8fafc"))
            painter.drawText(
                badge_rect.adjusted(7, 0, -7, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                elided,
            )


class ProgramFeedWindow(QMainWindow):
    """Dedicated clean 16:9 Program window designed for OBS Window Capture."""

    closed_signal = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Video Switcher - Program Output (OBS Capture)")
        icon = _load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(960, 540)
        self.canvas = VideoCanvas("", self)
        self.canvas.set_tally("#090b0e", "", width=0)
        self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
        self.setCentralWidget(self.canvas)

        # Double-click toggles frameless clean mode
        self.canvas.double_clicked.connect(self._toggle_frameless)

    def _toggle_frameless(self) -> None:
        frameless = bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, not frameless)
        self.show()

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        if self.isVisible():
            self.canvas.set_frame(frame_bgr)

    def closeEvent(self, event) -> None:
        self.closed_signal.emit()
        super().closeEvent(event)


class _NoWheelComboBox(QComboBox):
    """QComboBox that ignores mouse scroll wheel when closed so scrolling never changes input accidentally."""

    def wheelEvent(self, event) -> None:
        event.ignore()


class _LabelLineEdit(QLineEdit):
    """Compact channel label input that pauses global hotkeys while typing and commits on Enter/Esc."""

    focus_changed = Signal(bool)

    def focusInEvent(self, event) -> None:
        self.focus_changed.emit(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            self.clearFocus()
            event.accept()
            return
        super().keyPressEvent(event)


def _source_identity(spec: Optional[dict]) -> Optional[Tuple]:
    """Return a hashable uniqueness key for concrete inputs; None for reusable fallback sources."""
    if not spec:
        return None
    kind = spec.get("type")
    if kind == "display":
        return ("display", int(spec.get("index", 1)))
    if kind == "camera":
        return ("camera", str(spec.get("name", "")), str(spec.get("display_suffix", "")))
    if kind == "ndi":
        return ("ndi", str(spec.get("name", "")))
    if kind == "window":
        return ("window", int(spec.get("hwnd", 0)))
    if kind in ("video", "image"):
        path = str(spec.get("path", "")).strip()
        return (kind, os.path.normcase(os.path.abspath(path))) if path else None
    return None


class ChannelCard(QFrame):
    """Multiview channel card with live preview, tally, source selector, and fit/mirror controls."""

    preview_requested = Signal(str)
    cut_requested = Signal(str)
    source_changed = Signal(str, dict)
    video_play_pause_requested = Signal(str)
    video_restart_requested = Signal(str)
    video_loop_changed = Signal(str, bool)
    remove_requested = Signal(str)
    label_changed = Signal(str, str)
    label_editing_changed = Signal(bool)

    def __init__(
        self,
        slot_id: str,
        index_num: int,
        removable: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.slot_id = slot_id
        self.index_num = index_num
        self.removable = removable
        self.setObjectName("ChannelCard")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(4)
        self.index_pill = QLabel(f"IN {index_num}")
        self.index_pill.setStyleSheet(
            "background-color: #162033; color: #93c5fd; border: 1px solid #263654;"
            "border-radius: 5px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
        )
        hdr_row.addWidget(self.index_pill)

        self.label_edit = _LabelLineEdit()
        self.label_edit.setObjectName("ChannelLabelEdit")
        self.label_edit.setPlaceholderText(f"Rename kamera {index_num}...")
        self.label_edit.setMaxLength(40)
        self.label_edit.setMinimumWidth(0)
        self.label_edit.setMaximumHeight(24)
        self.label_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.label_edit.setClearButtonEnabled(True)
        self.label_edit.setToolTip("Beri / ubah nama kamera ini (tekan Enter untuk simpan, kosongkan untuk reset)")
        self.label_edit.textChanged.connect(self._on_label_text_changed)
        self.label_edit.focus_changed.connect(self.label_editing_changed.emit)
        hdr_row.addWidget(self.label_edit, 1)
        layout.addLayout(hdr_row)

        self.canvas = VideoCanvas(f"IN {index_num}")
        self.canvas.setMinimumHeight(96)
        self.canvas.clicked.connect(lambda: self.preview_requested.emit(self.slot_id))
        self.canvas.double_clicked.connect(lambda: self.cut_requested.emit(self.slot_id))
        layout.addWidget(self.canvas, 1)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.combo = _NoWheelComboBox()
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(6)
        self.combo.setMinimumWidth(70)
        self.combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.combo.currentIndexChanged.connect(self._on_combo_changed)
        row1.addWidget(self.combo, 1)

        self.browse_btn = QToolButton()
        self.browse_btn.setText("File")
        self.browse_btn.setToolTip("Pilih file Video (MP4/MKV/MOV/AVI/WEBM) atau Gambar (PNG/JPG)")
        self.browse_btn.clicked.connect(self._browse_media)
        row1.addWidget(self.browse_btn)

        if removable:
            self.remove_btn = QToolButton()
            self.remove_btn.setText("x")
            self.remove_btn.setStyleSheet("padding: 3px 6px; color: #f87171;")
            self.remove_btn.setToolTip("Hapus slot input ini")
            self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.slot_id))
            row1.addWidget(self.remove_btn)
        else:
            self.remove_btn = None

        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self.res_combo = _NoWheelComboBox()
        self.res_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.res_combo.setMinimumContentsLength(7)
        self.res_combo.setMinimumWidth(75)
        self.res_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.res_combo.setToolTip("Pilih resolusi tangkapan kamera (contoh: 1920x1080, 1280x720)")
        self.res_combo.currentIndexChanged.connect(self._on_res_changed)
        row2.addWidget(self.res_combo, 1)

        # Compact playback controls shown only when a Video File source is active
        self.video_ctrl_bar = QWidget()
        self.video_ctrl_bar.setMinimumWidth(0)
        self.video_ctrl_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        vctrl_layout = QHBoxLayout(self.video_ctrl_bar)
        vctrl_layout.setContentsMargins(0, 0, 0, 0)
        vctrl_layout.setSpacing(2)

        self.vid_play_btn = QToolButton()
        self.vid_play_btn.setText("Pause")
        self.vid_play_btn.setStyleSheet("padding: 3px 6px; font-size: 11px;")
        self.vid_play_btn.setToolTip("Play / Pause video")
        self.vid_play_btn.clicked.connect(lambda: self.video_play_pause_requested.emit(self.slot_id))
        vctrl_layout.addWidget(self.vid_play_btn)

        self.vid_restart_btn = QToolButton()
        self.vid_restart_btn.setText("Rst")
        self.vid_restart_btn.setStyleSheet("padding: 3px 6px; font-size: 11px;")
        self.vid_restart_btn.setToolTip("Ulangi video dari awal")
        self.vid_restart_btn.clicked.connect(lambda: self.video_restart_requested.emit(self.slot_id))
        vctrl_layout.addWidget(self.vid_restart_btn)

        self.vid_loop_chk = QCheckBox("Loop")
        self.vid_loop_chk.setChecked(True)
        self.vid_loop_chk.setStyleSheet("font-size: 11px;")
        self.vid_loop_chk.toggled.connect(lambda chk: self.video_loop_changed.emit(self.slot_id, chk))
        vctrl_layout.addWidget(self.vid_loop_chk)

        self.video_ctrl_bar.setVisible(False)
        row2.addWidget(self.video_ctrl_bar, 1)

        self.fit_combo = _NoWheelComboBox()
        self.fit_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.fit_combo.setMinimumContentsLength(5)
        self.fit_combo.setMinimumWidth(62)
        self.fit_combo.setMaximumWidth(84)
        self.fit_combo.addItem("Contain", "contain")
        self.fit_combo.addItem("Cover", "cover")
        self.fit_combo.addItem("Stretch", "stretch")
        self.fit_combo.currentIndexChanged.connect(self._emit_current_config)
        row2.addWidget(self.fit_combo)
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(4)
        self.mirror_chk = QCheckBox("Mirror")
        self.mirror_chk.toggled.connect(self._emit_current_config)
        row3.addWidget(self.mirror_chk)

        self.status_lbl = QLabel("INIT")
        self.status_lbl.setMinimumWidth(0)
        self.status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_lbl.setStyleSheet("color: #94a3b8; font-size: 10px;")
        row3.addWidget(self.status_lbl, 1)
        layout.addLayout(row3)

        self._updating_combo = False
        self._custom_label: str = ""
        self._custom_image_path: str = ""
        self._custom_video_path: str = ""
        self._last_tally_key: str = ""
        self._last_frame_seq: int = -1
        self._last_status_text: str = ""
        self._last_status_bucket: str = ""
        self._refresh_resolution_options()

    def set_tally_border(self, state: str) -> None:
        if state == self._last_tally_key:
            return
        self._last_tally_key = state
        if state == "pgm":
            self.setStyleSheet("QFrame#ChannelCard { background-color: #17141d; border: 1px solid #ef4444; border-radius: 10px; }")
        elif state == "pvw":
            self.setStyleSheet("QFrame#ChannelCard { background-color: #111b1c; border: 1px solid #10b981; border-radius: 10px; }")
        elif state == "pip":
            self.setStyleSheet("QFrame#ChannelCard { background-color: #121829; border: 1px solid #3b82f6; border-radius: 10px; }")
        else:
            self.setStyleSheet("")

    def set_index_num(self, index_num: int) -> None:
        self.index_num = index_num
        self.index_pill.setText(f"IN {index_num}")
        self.label_edit.setPlaceholderText(f"Rename kamera {index_num}...")
        self.canvas.set_badge(f"IN {index_num}")

    @property
    def custom_label(self) -> str:
        return self._custom_label

    def set_custom_label(self, label: str, emit: bool = False) -> None:
        clean = label.strip()
        self._custom_label = clean
        self.label_edit.blockSignals(True)
        self.label_edit.setText(clean)
        self.label_edit.blockSignals(False)
        if emit:
            self.label_changed.emit(self.slot_id, clean)

    def _on_label_text_changed(self, text: str) -> None:
        clean = text.strip()
        if clean == self._custom_label:
            return
        self._custom_label = clean
        self.label_changed.emit(self.slot_id, clean)

    def populate_options(
        self,
        monitors: List[MonitorInfo],
        cameras: List[CameraInfo],
        windows: Optional[List[WindowInfo]] = None,
        ndi_sources: Optional[List[NDISourceInfo]] = None,
        selected_spec: Optional[dict] = None,
        excluded_keys: Optional[set] = None,
        refresh_resolutions: bool = True,
    ) -> None:
        prev_data = selected_spec or self.combo.currentData()
        own_key = _source_identity(prev_data)
        blocked = set(excluded_keys or ())
        if own_key is not None:
            blocked.discard(own_key)

        candidate_items: List[Tuple[str, dict]] = []
        for mon in monitors:
            spec = {"type": "display", "index": mon.index, "label": mon.label}
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[Display] {mon.label}", spec))
        for cam in cameras:
            spec = {
                "type": "camera",
                "name": cam.name,
                "alt_name": cam.alt_name,
                "dshow_index": cam.dshow_index,
                "display_suffix": cam.display_suffix,
                "label": cam.label,
            }
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[Camera] {cam.label}", spec))
        for ndi in (ndi_sources or []):
            spec = {"type": "ndi", "name": ndi.name, "url": ndi.url, "label": ndi.name}
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[NDI] {ndi.label}", spec))
        for win in (windows or []):
            spec = {"type": "window", "hwnd": win.hwnd, "label": win.title}
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[Window] {win.label}", spec))
        candidate_items.append(("[Pattern] Color Bars (Standby)", {"type": "pattern", "label": f"Standby {self.index_num}"}))
        if self._custom_video_path:
            spec = {"type": "video", "path": self._custom_video_path}
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[Video] {self._custom_video_path.split('/')[-1].split('\\')[-1]}", spec))
        if self._custom_image_path:
            spec = {"type": "image", "path": self._custom_image_path}
            if _source_identity(spec) not in blocked:
                candidate_items.append((f"[Image] {self._custom_image_path.split('/')[-1].split('\\')[-1]}", spec))

        if selected_spec is None and self.combo.count() == len(candidate_items):
            unchanged = all(
                self.combo.itemText(i) == lbl and _source_identity(self.combo.itemData(i)) == _source_identity(sp)
                for i, (lbl, sp) in enumerate(candidate_items)
            )
            if unchanged:
                if refresh_resolutions:
                    self._refresh_resolution_options()
                return

        self._updating_combo = True
        self.combo.clear()
        for lbl, sp in candidate_items:
            self.combo.addItem(lbl, sp)

        # Restore selection
        if prev_data:
            for i in range(self.combo.count()):
                d = self.combo.itemData(i)
                if d and d.get("type") == prev_data.get("type"):
                    if d["type"] == "display" and d.get("index") == prev_data.get("index"):
                        self.combo.setCurrentIndex(i)
                        break
                    if d["type"] == "camera" and d.get("name") == prev_data.get("name"):
                        if (d.get("display_suffix", "") == prev_data.get("display_suffix", "")) or (
                            not prev_data.get("display_suffix")
                        ):
                            self.combo.setCurrentIndex(i)
                            break
                    if d["type"] == "ndi" and d.get("name") == prev_data.get("name"):
                        self.combo.setCurrentIndex(i)
                        break
                    if d["type"] == "window" and d.get("hwnd") == prev_data.get("hwnd"):
                        self.combo.setCurrentIndex(i)
                        break
                    if d["type"] == "pattern":
                        self.combo.setCurrentIndex(i)
                        break
                    if d["type"] in ("image", "video") and d.get("path") == prev_data.get("path"):
                        self.combo.setCurrentIndex(i)
                        break

        self._updating_combo = False
        if refresh_resolutions:
            self._refresh_resolution_options()

    def select_spec(self, spec: dict) -> None:
        self._updating_combo = True
        for i in range(self.combo.count()):
            d = self.combo.itemData(i)
            if not d or d.get("type") != spec.get("type"):
                continue
            if d["type"] == "display" and d.get("index") == spec.get("index"):
                self.combo.setCurrentIndex(i)
                break
            if d["type"] == "camera" and d.get("name") == spec.get("name"):
                if (d.get("display_suffix", "") == spec.get("display_suffix", "")) or (
                    not spec.get("display_suffix")
                ):
                    self.combo.setCurrentIndex(i)
                    break
            if d["type"] == "ndi" and d.get("name") == spec.get("name"):
                self.combo.setCurrentIndex(i)
                break
            if d["type"] == "window" and d.get("hwnd") == spec.get("hwnd"):
                self.combo.setCurrentIndex(i)
                break
            if d["type"] == "pattern":
                self.combo.setCurrentIndex(i)
                break
        self._updating_combo = False
        self._refresh_resolution_options(spec.get("resolution", ""))

    def _refresh_resolution_options(self, preferred_res: Optional[str] = None, cached_only: bool = True) -> None:
        data = self.combo.currentData() or {}
        kind = data.get("type")
        is_video = kind == "video"
        self.res_combo.setVisible(not is_video)
        self.video_ctrl_bar.setVisible(is_video)

        prev_res = preferred_res if preferred_res is not None else (self.res_combo.currentData() or "")
        self.res_combo.blockSignals(True)
        self.res_combo.clear()

        if kind == "camera":
            cam_name = str(data.get("name", ""))
            self.res_combo.setEnabled(True)
            self.res_combo.addItem("Res: Auto", "")
            for res in list_camera_resolutions(cam_name, cached_only=cached_only):
                self.res_combo.addItem(res, res)
            idx = self.res_combo.findData(prev_res)
            self.res_combo.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self.res_combo.setEnabled(False)
            self.res_combo.addItem("Res: Native", "")
            self.res_combo.setCurrentIndex(0)

        self.res_combo.blockSignals(False)

    def current_config(self) -> dict:
        data = dict(self.combo.currentData() or {"type": "pattern", "label": f"IN {self.index_num}"})
        data["fit_mode"] = self.fit_combo.currentData() or "contain"
        data["mirror"] = self.mirror_chk.isChecked()
        data["resolution"] = (self.res_combo.currentData() or "") if data.get("type") == "camera" else ""
        data["loop"] = self.vid_loop_chk.isChecked()
        return data

    def _on_combo_changed(self) -> None:
        if not self._updating_combo:
            self._refresh_resolution_options(cached_only=False)
            self._emit_current_config()

    def _on_res_changed(self) -> None:
        if not self._updating_combo:
            self._emit_current_config()

    def _emit_current_config(self) -> None:
        if not self._updating_combo:
            self.source_changed.emit(self.slot_id, self.current_config())

    def set_media_file(self, path: str) -> None:
        """Select a local video or image file as this channel's source."""
        norm = path.replace("\\", "/")
        ext = "." + norm.rsplit(".", 1)[-1].lower() if "." in norm else ""
        is_video = ext in VideoFileSource.VIDEO_EXTENSIONS
        media_type = "video" if is_video else "image"
        prefix = "[Video]" if is_video else "[Image]"

        if is_video:
            self._custom_video_path = path
        else:
            self._custom_image_path = path

        self._updating_combo = True
        for i in range(self.combo.count() - 1, -1, -1):
            d = self.combo.itemData(i)
            if d and d.get("type") == media_type:
                self.combo.removeItem(i)
        name = norm.split("/")[-1]
        self.combo.addItem(f"{prefix} {name}", {"type": media_type, "path": path})
        self.combo.setCurrentIndex(self.combo.count() - 1)
        self._updating_combo = False
        self._refresh_resolution_options()
        self._emit_current_config()

    def _browse_media(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Pilih File Video atau Gambar",
            "",
            "Media Files (*.mp4 *.mkv *.mov *.avi *.webm *.flv *.m4v *.ts *.wmv *.png *.jpg *.jpeg *.bmp *.webp);;"
            "Video Files (*.mp4 *.mkv *.mov *.avi *.webm *.flv *.m4v *.ts *.wmv);;"
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if path:
            self.set_media_file(path)


class MainWindow(QMainWindow):
    """Main Broadcast Video Switcher Application Window."""

    INITIAL_SLOTS = ["ch1", "ch2", "ch3", "ch4", "ch5"]
    _async_discovery_done = Signal(object, object, object, object)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Switcher Studio — Display Capture & Iriun to OBS")
        icon = _load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(1320, max(960, avail.width() - 32))
            h = min(820, max(640, avail.height() - 32))
            self.resize(w, h)
        else:
            self.resize(1240, 780)
        self.setStyleSheet(DARK_STYLESHEET)

        self.engine = SwitcherEngine(width=1920, height=1080, fps=30)
        self.hw_info = detect_hw_capabilities()
        self.hw_accel_enabled: bool = True
        self.monitors: List[MonitorInfo] = []
        self.cameras: List[CameraInfo] = []
        self.windows: List[WindowInfo] = []
        self.ndi_sources: List[NDISourceInfo] = []
        self.slot_ids: List[str] = list(self.INITIAL_SLOTS)
        self._next_slot_num: int = len(self.INITIAL_SLOTS) + 1
        self._num_shortcuts: Dict[int, QShortcut] = {}
        self._hotkeys: List[QShortcut] = []
        self._channel_labels: Dict[str, str] = self._load_channel_labels()
        self.cards: Dict[str, ChannelCard] = {}
        self.program_window: Optional[ProgramFeedWindow] = None
        self._ui_tick: int = 0
        self._last_pgm_seq: int = -1
        self._last_pvw_seq: int = -1
        self._last_badge_key: tuple = ()
        self._last_stats_text: str = ""

        self._build_ui()
        self._bind_shortcuts()
        self._async_discovery_done.connect(self._on_async_discovery_done)
        self._init_devices_and_defaults()

        self.engine.start()

        # UI refresh timer (~30 fps)
        self._ui_timer = QTimer(self)
        self._ui_timer.timeout.connect(self._refresh_ui)

        # Debounced hotplug refresh when USB capture card or USB display is connected/disconnected
        self._hotplug_timer = QTimer(self)
        self._hotplug_timer.setSingleShot(True)
        self._hotplug_timer.setInterval(900)
        self._hotplug_timer.timeout.connect(self._start_async_discovery)
        self._ui_timer.start(33)

        # Hide main switcher from screen capture by default & run full device discovery asynchronously
        QTimer.singleShot(80, lambda: self._set_exclude_from_capture(True))
        QTimer.singleShot(100, self._start_async_discovery)

        # Default to NDI Output when available, otherwise OBS Window Capture
        default_mode = "ndi" if self.engine.ndi_output.available else "obs_window"
        self.set_output_mode(default_mode)

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # ── Top Bar (2 compact rows so controls never overflow horizontally) ─
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_vbox = QVBoxLayout(top_bar)
        top_vbox.setContentsMargins(10, 6, 10, 6)
        top_vbox.setSpacing(6)

        top_row1 = QHBoxLayout()
        top_row1.setSpacing(8)

        brand_badge = QLabel()
        brand_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_badge.setFixedSize(28, 28)
        logo_path = _find_asset("logo.png")
        if logo_path is not None:
            pix = QPixmap(str(logo_path)).scaled(
                28,
                28,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            brand_badge.setPixmap(pix)
            brand_badge.setStyleSheet("background: transparent;")
        else:
            brand_badge.setText("VS")
            brand_badge.setStyleSheet(
                "background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3b82f6, stop:1 #1d4ed8);"
                "color: #ffffff; font-weight: 800; font-size: 11px; border-radius: 6px;"
            )
        top_row1.addWidget(brand_badge)

        title_lbl = QLabel("VIDEO SWITCHER")
        title_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #f8fafc; letter-spacing: 0.7px;")
        top_row1.addWidget(title_lbl)

        studio_tag = QLabel("STUDIO")
        studio_tag.setStyleSheet(
            "background-color: #1b2436; color: #60a5fa; border: 1px solid #2b3c5e;"
            "border-radius: 4px; padding: 1px 6px; font-size: 10px; font-weight: 700; letter-spacing: 0.8px;"
        )
        top_row1.addWidget(studio_tag)

        self.format_combo = _NoWheelComboBox()
        self.format_combo.addItem("1080p @ 30 fps", (1920, 1080, 30))
        self.format_combo.addItem("1080p @ 60 fps", (1920, 1080, 60))
        self.format_combo.addItem("720p @ 30 fps", (1280, 720, 30))
        self.format_combo.addItem("720p @ 60 fps", (1280, 720, 60))
        self.format_combo.setCurrentIndex(0)
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        top_row1.addWidget(self.format_combo)

        self.exclude_chk = QCheckBox("Hide from Capture")
        self.exclude_chk.setChecked(True)
        self.exclude_chk.setToolTip("Sembunyikan jendela switcher dari screen capture agar tidak terjadi efek cermin")
        self.exclude_chk.toggled.connect(self._set_exclude_from_capture)
        top_row1.addWidget(self.exclude_chk)

        self.direct_cut_chk = QCheckBox("Direct Cut")
        self.direct_cut_chk.setToolTip("Klik input langsung memotong ke Program tanpa lewat Preview")
        top_row1.addWidget(self.direct_cut_chk)

        top_row1.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setToolTip("Refresh daftar monitor dan kamera (Iriun, Camo, USB)")
        self.refresh_btn.clicked.connect(self._refresh_devices)
        top_row1.addWidget(self.refresh_btn)

        top_vbox.addLayout(top_row1)

        top_row2 = QHBoxLayout()
        top_row2.setSpacing(8)

        # Output Selector: NDI vs OBS
        out_lbl = QLabel("Output:")
        out_lbl.setStyleSheet("color: #94a3b8; font-weight: 700;")
        top_row2.addWidget(out_lbl)

        self.output_mode_combo = _NoWheelComboBox()
        self.output_mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.output_mode_combo.setMinimumContentsLength(10)
        self.output_mode_combo.setMinimumWidth(170)
        self.output_mode_combo.setMaximumWidth(230)
        if self.engine.ndi_output.available:
            self.output_mode_combo.addItem("NDI Output (OBS / EW NDI)", "ndi")
        self.output_mode_combo.addItem("OBS Virtual Camera", "obs_vcam")
        self.output_mode_combo.addItem("OBS Window Capture (Clean Feed)", "obs_window")
        if self.engine.ndi_output.available:
            self.output_mode_combo.addItem("NDI + OBS Virtual Camera", "both")
        self.output_mode_combo.addItem("OFF (Preview Lokal Saja)", "off")
        self.output_mode_combo.currentIndexChanged.connect(self._on_output_mode_changed)
        top_row2.addWidget(self.output_mode_combo)

        self.output_badge = QLabel("OFF")
        self.output_badge.setStyleSheet(
            "background-color: #242936; color: #94a3b8; border-radius: 5px; padding: 4px 8px; font-weight: 700;"
        )
        top_row2.addWidget(self.output_badge)

        self.ndi_cfg_btn = QToolButton()
        self.ndi_cfg_btn.setText("NDI Config")
        self.ndi_cfg_btn.setEnabled(self.engine.ndi_output.available)
        self.ndi_cfg_btn.setToolTip("Atur nama stream NDI, diagnostik EasyWorship/OBS & NDI Preview")
        self.ndi_cfg_btn.clicked.connect(self._open_ndi_config)
        top_row2.addWidget(self.ndi_cfg_btn)

        self.guide_btn = QPushButton("? Guide")
        self.guide_btn.clicked.connect(self._show_obs_guide)
        top_row2.addWidget(self.guide_btn)

        top_row2.addStretch(1)

        self.hw_chk = QCheckBox(self.hw_info.summary_label)
        self.hw_chk.setChecked(True)
        self.hw_chk.setToolTip(
            f"Hardware Acceleration Aktif ({self.hw_info.gpu_name})\n"
            f"- OpenGL UI: {'Ya' if self.hw_info.opengl_available else 'Tidak'}\n"
            f"- DXGI Screen Capture: {'Ya' if self.hw_info.dxgi_available else 'Tidak'}\n"
            f"- NVIDIA NVDEC (CUDA): {'Ya' if self.hw_info.nvdec_available else 'Tidak'}\n"
            f"- D3D11VA Video Decode: {'Ya' if self.hw_info.d3d11va_available else 'Tidak'}"
        )
        self.hw_chk.toggled.connect(self._on_hw_accel_toggled)
        self.hw_chk.setStyleSheet("color: #38bdf8; font-weight: 600;")
        top_row2.addWidget(self.hw_chk)

        top_vbox.addLayout(top_row2)

        main_layout.addWidget(top_bar)

        # ── Upper Stage: Preview | Transition Deck | Program ──────────────
        stage_layout = QHBoxLayout()
        stage_layout.setSpacing(8)

        # Preview Monitor
        pvw_box = QVBoxLayout()
        pvw_box.setSpacing(5)
        self.pvw_header = QLabel("  PREVIEW · PVW")
        self.pvw_header.setStyleSheet(
            "color: #34d399; font-weight: 700; font-size: 11px; letter-spacing: 0.6px;"
            "background-color: #0f1b1a; border: 1px solid #134e4a; border-radius: 5px; padding: 3px 8px;"
        )
        pvw_box.addWidget(self.pvw_header)
        self.pvw_canvas = VideoCanvas("PVW")
        self.pvw_canvas.set_tally("#10b981", "PREVIEW", 3)
        self.pvw_canvas.setMinimumHeight(180)
        pvw_box.addWidget(self.pvw_canvas, 1)
        stage_layout.addLayout(pvw_box, 5)

        # Center Transition & PiP Deck
        deck = QFrame()
        deck.setObjectName("ControlDeck")
        deck.setFixedWidth(268)
        deck_layout = QVBoxLayout(deck)
        deck_layout.setContentsMargins(10, 10, 10, 10)
        deck_layout.setSpacing(8)

        trans_hdr = QLabel("TRANSITION & MIX")
        trans_hdr.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 700; letter-spacing: 0.9px;")
        deck_layout.addWidget(trans_hdr)

        btn_row = QHBoxLayout()
        self.cut_btn = QPushButton("CUT")
        self.cut_btn.setObjectName("CutBtn")
        self.cut_btn.clicked.connect(self._on_cut)
        btn_row.addWidget(self.cut_btn)

        self.auto_btn = QPushButton("AUTO")
        self.auto_btn.setObjectName("AutoBtn")
        self.auto_btn.clicked.connect(self._on_auto)
        btn_row.addWidget(self.auto_btn)
        deck_layout.addLayout(btn_row)

        # Style + Duration + FTB
        controls_col = QVBoxLayout()
        controls_col.setSpacing(6)

        self.style_combo = _NoWheelComboBox()
        self.style_combo.addItem("Fade / Mix", "fade")
        self.style_combo.addItem("Wipe Left", "wipe_left")
        self.style_combo.addItem("Wipe Right", "wipe_right")
        self.style_combo.addItem("Slide Push", "slide")
        self.style_combo.currentIndexChanged.connect(self._on_transition_style_changed)
        controls_col.addWidget(self.style_combo)

        dur_row = QHBoxLayout()
        dur_row.addWidget(QLabel("Dur (ms):"))
        self.dur_spin = QSpinBox()
        self.dur_spin.setRange(100, 3000)
        self.dur_spin.setSingleStep(100)
        self.dur_spin.setValue(600)
        self.dur_spin.valueChanged.connect(self._on_duration_changed)
        dur_row.addWidget(self.dur_spin, 1)
        controls_col.addLayout(dur_row)

        self.ftb_btn = QPushButton("FTB (Fade to Black)")
        self.ftb_btn.setObjectName("FtbBtn")
        self.ftb_btn.setCheckable(True)
        self.ftb_btn.toggled.connect(self._on_ftb_toggled)
        controls_col.addWidget(self.ftb_btn)
        deck_layout.addLayout(controls_col)

        # PiP Module Card
        pip_box = QFrame()
        pip_box.setObjectName("PipGroup")
        pip_layout = QVBoxLayout(pip_box)
        pip_layout.setContentsMargins(8, 7, 8, 7)
        pip_layout.setSpacing(6)

        self.pip_chk = QCheckBox("Picture-in-Picture (PiP)")
        self.pip_chk.setStyleSheet("font-weight: 700; color: #60a5fa;")
        self.pip_chk.toggled.connect(self._on_pip_changed)
        pip_layout.addWidget(self.pip_chk)

        pip_row1 = QHBoxLayout()
        pip_row1.setSpacing(5)
        self.pip_source_combo = _NoWheelComboBox()
        for i, sid in enumerate(self.slot_ids, start=1):
            self.pip_source_combo.addItem(f"PiP: IN {i}", sid)
        self.pip_source_combo.setCurrentIndex(1)  # Default to IN 2 (Iriun)
        self.pip_source_combo.currentIndexChanged.connect(self._on_pip_changed)
        pip_row1.addWidget(self.pip_source_combo, 1)

        self.pip_corner_combo = _NoWheelComboBox()
        self.pip_corner_combo.addItem("Bottom Right", "bottom_right")
        self.pip_corner_combo.addItem("Bottom Left", "bottom_left")
        self.pip_corner_combo.addItem("Top Right", "top_right")
        self.pip_corner_combo.addItem("Top Left", "top_left")
        self.pip_corner_combo.currentIndexChanged.connect(self._on_pip_changed)
        pip_row1.addWidget(self.pip_corner_combo)
        pip_layout.addLayout(pip_row1)

        pip_row2 = QHBoxLayout()
        pip_row2.setSpacing(6)
        size_lbl = QLabel("Size")
        size_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        pip_row2.addWidget(size_lbl)
        self.pip_size_slider = QSlider(Qt.Orientation.Horizontal)
        self.pip_size_slider.setRange(16, 45)
        self.pip_size_slider.setValue(28)
        self.pip_size_slider.valueChanged.connect(self._on_pip_changed)
        pip_row2.addWidget(self.pip_size_slider, 1)
        pip_layout.addLayout(pip_row2)

        deck_layout.addWidget(pip_box)

        deck_layout.addStretch(1)
        stage_layout.addWidget(deck)

        # Program Monitor
        pgm_box = QVBoxLayout()
        pgm_box.setSpacing(5)
        self.pgm_header = QLabel("  PROGRAM · ON AIR")
        self.pgm_header.setStyleSheet(
            "color: #f87171; font-weight: 700; font-size: 11px; letter-spacing: 0.6px;"
            "background-color: #1f1218; border: 1px solid #7f1d1d; border-radius: 5px; padding: 3px 8px;"
        )
        pgm_box.addWidget(self.pgm_header)
        self.pgm_canvas = VideoCanvas("PGM")
        self.pgm_canvas.set_tally("#ef4444", "ON AIR", 3)
        self.pgm_canvas.setMinimumHeight(180)
        pgm_box.addWidget(self.pgm_canvas, 1)
        stage_layout.addLayout(pgm_box, 5)

        main_layout.addLayout(stage_layout, 3)

        # ── Lower Stage: Dynamic Multiview Input Rack (5 initial, expandable) ─
        mv_hdr = QHBoxLayout()
        mv_title = QLabel("MULTIVIEW INPUTS  (Klik = Preview  |  Double-Click = Cut  |  Shortcut: 1-9, Space=AUTO, C=CUT, P=PiP)")
        mv_title.setStyleSheet("color: #94a3b8; font-weight: 700; font-size: 11px; letter-spacing: 0.4px;")
        mv_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        mv_hdr.addWidget(mv_title, 1)

        self.out_stats_lbl = QLabel("1920x1080 @ 30.0 fps")
        self.out_stats_lbl.setStyleSheet(
            "color: #94a3b8; font-size: 11px; background-color: #131823;"
            "border: 1px solid #202838; border-radius: 5px; padding: 2px 8px;"
        )
        self.out_stats_lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        mv_hdr.addWidget(self.out_stats_lbl)

        self.add_input_btn = QPushButton("+ Tambah Input")
        self.add_input_btn.setObjectName("AddInputBtn")
        self.add_input_btn.setToolTip("Tambahkan slot input kamera/video baru (IN 6, IN 7, dst.)")
        self.add_input_btn.clicked.connect(lambda: self.add_input_channel())
        mv_hdr.addWidget(self.add_input_btn)
        main_layout.addLayout(mv_hdr)

        self.mv_scroll = QScrollArea()
        self.mv_scroll.setWidgetResizable(True)
        self.mv_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.mv_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.mv_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mv_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self.mv_container = QWidget()
        self.mv_grid = QGridLayout(self.mv_container)
        self.mv_grid.setContentsMargins(0, 0, 0, 0)
        self.mv_grid.setSpacing(8)
        for col in range(5):
            self.mv_grid.setColumnStretch(col, 1)

        for idx, sid in enumerate(self.slot_ids, start=1):
            card = self._create_channel_card(sid, idx, removable=False)
            self.cards[sid] = card

        self._relayout_cards()
        self.mv_scroll.setWidget(self.mv_container)
        main_layout.addWidget(self.mv_scroll, 2)

    def _create_channel_card(self, sid: str, index_num: int, removable: bool) -> ChannelCard:
        card = ChannelCard(sid, index_num, removable=removable)
        saved_lbl = self._channel_labels.get(sid, "")
        if saved_lbl:
            card.set_custom_label(saved_lbl, emit=False)
        card.preview_requested.connect(self._on_card_clicked)
        card.cut_requested.connect(self._on_card_double_clicked)
        card.source_changed.connect(self._on_channel_source_changed)
        card.label_changed.connect(self._on_channel_label_changed)
        card.label_editing_changed.connect(lambda editing: self._set_hotkeys_enabled(not editing))
        card.video_play_pause_requested.connect(self._on_video_play_pause)
        card.video_restart_requested.connect(self._on_video_restart)
        card.video_loop_changed.connect(self._on_video_loop_changed)
        card.remove_requested.connect(self.remove_input_channel)
        return card

    def _sync_pip_combo(self) -> None:
        prev_pip = self.pip_source_combo.currentData()
        self.pip_source_combo.blockSignals(True)
        self.pip_source_combo.clear()
        for i, sid in enumerate(self.slot_ids, start=1):
            card = self.cards.get(sid)
            lbl = card.custom_label if card is not None else ""
            text = f"PiP: IN {i} ({lbl})" if lbl else f"PiP: IN {i}"
            self.pip_source_combo.addItem(text, sid)
        pip_idx = self.pip_source_combo.findData(prev_pip)
        self.pip_source_combo.setCurrentIndex(pip_idx if pip_idx >= 0 else min(1, len(self.slot_ids) - 1))
        self.pip_source_combo.blockSignals(False)

    def _relayout_cards(self) -> None:
        while self.mv_grid.count():
            self.mv_grid.takeAt(0)

        multi_row = len(self.slot_ids) > 5
        for idx, sid in enumerate(self.slot_ids):
            card = self.cards[sid]
            card.set_index_num(idx + 1)
            card.setMinimumHeight(210 if multi_row else 0)
            row = idx // 5
            col = idx % 5
            self.mv_grid.addWidget(card, row, col)

        self._sync_pip_combo()

    def add_input_channel(self, spec: Optional[dict] = None) -> str:
        """Add a new input channel (IN 6, IN 7, ...) beyond the initial 5."""
        sid = f"ch{self._next_slot_num}"
        self._next_slot_num += 1
        display_num = len(self.slot_ids) + 1
        self.slot_ids.append(sid)

        card = self._create_channel_card(sid, display_num, removable=True)
        self.cards[sid] = card

        if spec is None:
            used_cams = {
                c.current_config().get("name")
                for s_id, c in self.cards.items()
                if s_id != sid and c.current_config().get("type") == "camera"
            }
            next_cam = next(
                (cam for cam in self.cameras if not cam.is_virtual_obs and cam.name not in used_cams),
                None,
            )
            if next_cam is not None:
                spec = {"type": "camera", "name": next_cam.name, "alt_name": next_cam.alt_name}
            else:
                used_ndi = {
                    c.current_config().get("name")
                    for s_id, c in self.cards.items()
                    if s_id != sid and c.current_config().get("type") == "ndi"
                }
                next_ndi = next(
                    (n for n in self.ndi_sources if not n.is_self_loopback and n.name not in used_ndi),
                    None,
                )
                if next_ndi is not None:
                    spec = {"type": "ndi", "name": next_ndi.name, "url": next_ndi.url}
                else:
                    spec = {"type": "pattern", "label": f"Color Bars {display_num}"}

        card.populate_options(
            self.monitors,
            self.cameras,
            self.windows,
            self.ndi_sources,
            spec,
            excluded_keys=self._excluded_keys_for_slot(sid),
        )
        card.select_spec(spec)
        self._apply_channel_source(sid, card.current_config())
        self._refresh_all_channel_options(skip_slot=sid, refresh_resolutions=False)
        self._relayout_cards()
        self._refresh_number_shortcuts()

        # Scroll down smoothly to show the newly added row
        QTimer.singleShot(
            30,
            lambda: self.mv_scroll.verticalScrollBar().setValue(self.mv_scroll.verticalScrollBar().maximum()),
        )
        return sid

    def remove_input_channel(self, slot_id: str) -> None:
        if len(self.slot_ids) <= 5 or slot_id not in self.slot_ids:
            return
        self.slot_ids.remove(slot_id)
        card = self.cards.pop(slot_id, None)
        self.engine.remove_slot(slot_id)
        if card is not None:
            self.mv_grid.removeWidget(card)
            card.deleteLater()
        self._refresh_all_channel_options(refresh_resolutions=False)
        self._relayout_cards()
        self._refresh_number_shortcuts()

    def _refresh_number_shortcuts(self) -> None:
        for sc in self._num_shortcuts.values():
            sc.setEnabled(False)
            sc.deleteLater()
        self._num_shortcuts.clear()
        for idx, sid in enumerate(self.slot_ids[:9], start=1):
            sc = QShortcut(QKeySequence(str(idx)), self)
            sc.activated.connect(lambda s=sid: self._on_card_clicked(s))
            self._num_shortcuts[idx] = sc

    def _bind_shortcuts(self) -> None:
        self._refresh_number_shortcuts()

        for key_seq, slot in (
            (QKeySequence(Qt.Key.Key_Space), self._on_auto),
            (QKeySequence("C"), self._on_cut),
            (QKeySequence(Qt.Key.Key_Return), self._on_cut),
            (QKeySequence("P"), self.pip_chk.toggle),
            (QKeySequence("B"), self.ftb_btn.toggle),
        ):
            sc = QShortcut(key_seq, self)
            sc.activated.connect(slot)
            self._hotkeys.append(sc)

    def _set_hotkeys_enabled(self, enabled: bool) -> None:
        for sc in self._num_shortcuts.values():
            sc.setEnabled(enabled)
        for sc in self._hotkeys:
            sc.setEnabled(enabled)

    @staticmethod
    def _labels_file_path() -> Path:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(base) / "VideoSwitcherStudio" / "channel_labels.json"

    def _load_channel_labels(self) -> Dict[str, str]:
        try:
            p = self._labels_file_path()
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
        except Exception:
            pass
        return {}

    def _save_channel_labels(self) -> None:
        try:
            p = self._labels_file_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._channel_labels, indent=2), encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _default_source_label(slot_id: str, cfg: dict) -> str:
        kind = cfg.get("type", "pattern")
        if kind == "display":
            return str(cfg.get("label") or f"Display {int(cfg.get('index', 1))}")
        if kind == "camera":
            return str(cfg.get("label") or cfg.get("name") or "Camera")
        if kind == "window":
            return str(cfg.get("label") or f"Window {int(cfg.get('hwnd', 0))}")
        if kind == "ndi":
            return str(cfg.get("name") or "NDI Input")
        if kind in ("video", "image"):
            path = str(cfg.get("path", "")).replace("\\", "/")
            return path.rsplit("/", 1)[-1] if path else kind.capitalize()
        return str(cfg.get("label") or f"Standby {slot_id.upper()}")

    def _on_channel_label_changed(self, slot_id: str, new_label: str) -> None:
        clean = new_label.strip()
        if clean:
            self._channel_labels[slot_id] = clean
        else:
            self._channel_labels.pop(slot_id, None)
        self._save_channel_labels()

        card = self.cards.get(slot_id)
        src = self.engine.get_source(slot_id)
        if src is not None and card is not None:
            src.label = clean or self._default_source_label(slot_id, card.current_config())
        self._sync_pip_combo()

    def _exclude_hwnds_set(self) -> set[int]:
        s: set[int] = set()
        try:
            s.add(int(self.winId()))
        except Exception:
            pass
        if self.program_window is not None:
            try:
                s.add(int(self.program_window.winId()))
            except Exception:
                pass
        return s

    def _init_devices_and_defaults(self) -> None:
        self.monitors = list_monitors()
        # Fast Windows registry scan (~2ms) at startup; full DirectShow/NDI/resolutions populate asynchronously
        self.cameras = list_cameras(fast=True)
        self.windows = list_windows(self._exclude_hwnds_set())
        self.ndi_sources = []

        # Group all Iriun cameras (1..4) in order, plus other cameras
        iriun_cams: List[CameraInfo] = []
        other_cams: List[CameraInfo] = []
        for cam in self.cameras:
            if "iriun" in cam.name.lower():
                iriun_cams.append(cam)
            elif not cam.is_virtual_obs:
                other_cams.append(cam)

        default_specs: Dict[str, dict] = {}
        if self.monitors:
            default_specs["ch1"] = {"type": "display", "index": self.monitors[0].index}
        else:
            default_specs["ch1"] = {"type": "pattern", "label": "Display Fallback"}

        # Assign remaining slots (IN 2..5) to Iriun #1..#4 first, then secondary displays/cameras/bars
        fallback_queue: List[dict] = [
            {"type": "camera", "name": c.name, "alt_name": c.alt_name} for c in iriun_cams
        ]
        for mon in self.monitors[1:]:
            fallback_queue.append({"type": "display", "index": mon.index})
        for c in other_cams:
            fallback_queue.append({"type": "camera", "name": c.name, "alt_name": c.alt_name})

        for idx, sid in enumerate(["ch2", "ch3", "ch4", "ch5"], start=2):
            if fallback_queue:
                default_specs[sid] = fallback_queue.pop(0)
            else:
                default_specs[sid] = {"type": "pattern", "label": f"Color Bars {idx}"}

        for sid, card in self.cards.items():
            spec = default_specs[sid]
            card.populate_options(
                self.monitors,
                self.cameras,
                self.windows,
                self.ndi_sources,
                spec,
                excluded_keys=self._excluded_keys_for_slot(sid, override_specs=default_specs),
            )
            card.select_spec(spec)
            self._apply_channel_source(sid, card.current_config())

        self.engine.program_id = "ch1"
        self.engine.preview_id = "ch2"
        self.engine.pip_source_id = "ch2"

    def _excluded_keys_for_slot(
        self, target_sid: str, override_specs: Optional[Dict[str, dict]] = None
    ) -> set:
        used: set = set()
        specs_map: Dict[str, dict] = dict(override_specs or {})
        for sid, card in self.cards.items():
            if sid not in specs_map:
                specs_map[sid] = card.current_config()
        for sid, cfg in specs_map.items():
            if sid == target_sid:
                continue
            key = _source_identity(cfg)
            if key is not None:
                used.add(key)
        return used

    def _refresh_all_channel_options(
        self, skip_slot: Optional[str] = None, refresh_resolutions: bool = True
    ) -> None:
        for sid, card in self.cards.items():
            if skip_slot is not None and sid == skip_slot:
                continue
            card.populate_options(
                self.monitors,
                self.cameras,
                self.windows,
                self.ndi_sources,
                excluded_keys=self._excluded_keys_for_slot(sid),
                refresh_resolutions=refresh_resolutions,
            )

    def _start_async_discovery(self) -> None:
        exclude = self._exclude_hwnds_set()

        def _worker() -> None:
            mons = list_monitors()
            cams = list_cameras(fast=False)
            wins = list_windows(exclude)
            ndis = list_ndi_sources(wait_ms=350)
            for c in cams:
                if not c.is_virtual_obs:
                    list_camera_resolutions(c.name, cached_only=False)
            try:
                self._async_discovery_done.emit(mons, cams, wins, ndis)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, name="AsyncDeviceDiscovery", daemon=True).start()

    def _on_async_discovery_done(self, mons, cams, wins, ndis) -> None:
        self.monitors = mons
        self.cameras = cams
        self.windows = wins
        self.ndi_sources = ndis
        self._refresh_all_channel_options(refresh_resolutions=True)

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                from ctypes.wintypes import MSG

                msg = MSG.from_address(int(message))
                # WM_DEVICECHANGE (0x0219): DBT_DEVNODES_CHANGED / ARRIVAL / REMOVECOMPLETE
                if msg.message == 0x0219 and msg.wParam in (0x0007, 0x8000, 0x8004):
                    if hasattr(self, "_hotplug_timer"):
                        self._hotplug_timer.start()
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _refresh_devices(self) -> None:
        self.monitors = list_monitors()
        self.cameras = list_cameras()
        self.windows = list_windows(self._exclude_hwnds_set())
        self.ndi_sources = list_ndi_sources(wait_ms=600)
        self._refresh_all_channel_options(refresh_resolutions=True)

    def _build_source(self, slot_id: str, cfg: dict) -> VideoSource:
        kind = cfg.get("type", "pattern")
        fit_mode = cfg.get("fit_mode", "contain")
        mirror = bool(cfg.get("mirror", False))
        w, h, fps = self.engine.width, self.engine.height, self.engine.fps

        if kind == "display":
            idx = int(cfg.get("index", 1))
            label = cfg.get("label") or f"Display {idx}"
            return DisplaySource(
                slot_id,
                monitor_index=idx,
                label=label,
                width=w,
                height=h,
                target_fps=fps,
                fit_mode=fit_mode,
                use_hw_accel=self.hw_accel_enabled,
            )
        if kind == "camera":
            name = cfg.get("name", "Iriun Webcam")
            alt = cfg.get("alt_name", "")
            res = cfg.get("resolution", "")
            dshow_idx = cfg.get("dshow_index")
            return CameraSource(
                slot_id,
                device_name=name,
                alt_name=alt,
                label=cfg.get("label") or name,
                width=w,
                height=h,
                target_fps=fps,
                fit_mode=fit_mode,
                mirror=mirror,
                capture_resolution=res,
                dshow_index=dshow_idx,
            )
        if kind == "window":
            hwnd = int(cfg.get("hwnd", 0))
            label = cfg.get("label") or f"Window {hwnd}"
            return WindowSource(
                slot_id,
                hwnd=hwnd,
                label=label,
                width=w,
                height=h,
                target_fps=fps,
                fit_mode=fit_mode,
                mirror=mirror,
            )
        if kind == "ndi":
            name = cfg.get("name", "")
            url = cfg.get("url", "")
            return NDIInputSource(
                slot_id,
                ndi_name=name,
                ndi_url=url,
                label=name or "NDI Input",
                width=w,
                height=h,
                fit_mode=fit_mode,
                mirror=mirror,
            )
        if kind == "video":
            path = cfg.get("path", "")
            loop = bool(cfg.get("loop", True))
            return VideoFileSource(
                slot_id,
                video_path=path,
                width=w,
                height=h,
                fit_mode=fit_mode,
                mirror=mirror,
                loop=loop,
                use_hw_accel=self.hw_accel_enabled,
            )
        if kind == "image":
            path = cfg.get("path", "")
            return ImageSource(slot_id, image_path=path, width=w, height=h, fit_mode=fit_mode)
        return TestPatternSource(slot_id, label=cfg.get("label", f"Standby {slot_id.upper()}"), width=w, height=h)

    def _on_hw_accel_toggled(self, checked: bool) -> None:
        self.hw_accel_enabled = checked
        for sid in self.slot_ids:
            card = self.cards.get(sid)
            if card is None:
                continue
            cfg = card.current_config()
            if cfg.get("type") in ("display", "video"):
                self._apply_channel_source(sid, cfg)

    def _on_video_play_pause(self, slot_id: str) -> None:
        src = self.engine.get_source(slot_id)
        if isinstance(src, VideoFileSource):
            paused = src.toggle_pause()
            self.cards[slot_id].vid_play_btn.setText("Play" if paused else "Pause")

    def _on_video_restart(self, slot_id: str) -> None:
        src = self.engine.get_source(slot_id)
        if isinstance(src, VideoFileSource):
            src.restart()
            self.cards[slot_id].vid_play_btn.setText("Pause")

    def _on_video_loop_changed(self, slot_id: str, loop: bool) -> None:
        src = self.engine.get_source(slot_id)
        if isinstance(src, VideoFileSource):
            src.set_loop(loop)

    def _apply_channel_source(self, slot_id: str, cfg: dict) -> None:
        src = self._build_source(slot_id, cfg)
        custom = self._channel_labels.get(slot_id, "").strip()
        if custom:
            src.label = custom
        self.engine.set_slot(slot_id, src)

    def _on_channel_source_changed(self, slot_id: str, cfg: dict) -> None:
        self._apply_channel_source(slot_id, cfg)
        self._refresh_all_channel_options(skip_slot=slot_id, refresh_resolutions=False)

    def _on_card_clicked(self, slot_id: str) -> None:
        if self.direct_cut_chk.isChecked():
            self.engine.cut_to(slot_id)
        else:
            self.engine.select_preview(slot_id)

    def _on_card_double_clicked(self, slot_id: str) -> None:
        self.engine.cut_to(slot_id)

    def _on_cut(self) -> None:
        self.engine.cut_to()

    def _on_auto(self) -> None:
        self.engine.trigger_auto()

    def _on_transition_style_changed(self) -> None:
        self.engine.transition_style = self.style_combo.currentData() or "fade"

    def _on_duration_changed(self, val: int) -> None:
        self.engine.transition_duration_ms = val

    def _on_ftb_toggled(self, checked: bool) -> None:
        self.engine.ftb_enabled = checked

    def _on_pip_changed(self) -> None:
        self.engine.pip_enabled = self.pip_chk.isChecked()
        self.engine.pip_source_id = self.pip_source_combo.currentData() or "ch2"
        self.engine.pip_corner = self.pip_corner_combo.currentData() or "bottom_right"
        self.engine.pip_scale = self.pip_size_slider.value() / 100.0

    def _on_format_changed(self) -> None:
        w, h, fps = self.format_combo.currentData()
        self.engine.set_output_format(w, h, fps)

    def _set_exclude_from_capture(self, exclude: bool) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            WDA_NONE = 0x00000000
            WDA_EXCLUDEFROMCAPTURE = 0x00000011
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE)
        except Exception:
            pass

    def set_output_mode(self, mode: str) -> None:
        idx = self.output_mode_combo.findData(mode)
        if idx < 0:
            idx = self.output_mode_combo.findData("off")
        if idx >= 0:
            self.output_mode_combo.blockSignals(True)
            self.output_mode_combo.setCurrentIndex(idx)
            self.output_mode_combo.blockSignals(False)
            self._apply_output_mode(self.output_mode_combo.currentData())

    def _on_output_mode_changed(self) -> None:
        mode = self.output_mode_combo.currentData() or "off"
        self._apply_output_mode(mode)

    def _apply_output_mode(self, mode: str) -> None:
        want_ndi = mode in ("ndi", "both")
        want_vcam = mode in ("obs_vcam", "both")
        want_window = mode == "obs_window"

        # Stop outputs that are not part of the selected mode
        if not want_ndi:
            self.engine.ndi_output.stop()
        if not want_vcam:
            self.engine.vcam_output.stop()
        if not want_window and self.program_window is not None and self.program_window.isVisible():
            self.program_window.close()

        errors: List[str] = []

        if want_ndi and not self.engine.ndi_output.start():
            errors.append(f"NDI Error: {self.engine.ndi_output.last_error or 'Gagal memulai NDI.'}")

        if want_vcam and not self.engine.vcam_output.start(self.engine.width, self.engine.height, self.engine.fps):
            errors.append(
                f"OBS Virtual Camera Error: {self.engine.vcam_output.last_error}\n"
                "(Pastikan Virtual Camera di aplikasi OBS tidak sedang dalam posisi Start.)"
            )

        if want_window:
            if self.program_window is None:
                self.program_window = ProgramFeedWindow()
                self.program_window.closed_signal.connect(self._on_program_window_closed)
            self.program_window.show()
            self.program_window.raise_()

        if errors:
            QMessageBox.warning(self, "Output Error", "\n\n".join(errors))
            if not self.engine.ndi_output.active and not self.engine.vcam_output.active:
                off_idx = self.output_mode_combo.findData("off")
                if off_idx >= 0:
                    self.output_mode_combo.blockSignals(True)
                    self.output_mode_combo.setCurrentIndex(off_idx)
                    self.output_mode_combo.blockSignals(False)

        self._update_output_badge()

    def _update_output_badge(self) -> None:
        ndi_on = self.engine.ndi_output.active
        vcam_on = self.engine.vcam_output.active
        win_on = self.program_window is not None and self.program_window.isVisible()

        if ndi_on and vcam_on:
            conns = self.engine.ndi_output.get_connection_count()
            text = f"LIVE: NDI ({conns}) + VCam" if conns > 0 else "LIVE: NDI + VCam"
            style = (
                "background-color: #064e3b; color: #34d399; border: 1px solid #10b981;"
                "border-radius: 6px; padding: 4px 10px; font-weight: 700;"
            )
            tip = f"NDI: {self.engine.ndi_output.resolved_name}\nVirtual Cam: {self.engine.vcam_output.device_name}"
        elif ndi_on:
            conns = self.engine.ndi_output.get_connection_count()
            text = f"LIVE: NDI ({conns} conn)" if conns > 0 else "LIVE: NDI"
            style = (
                "background-color: #064e3b; color: #34d399; border: 1px solid #10b981;"
                "border-radius: 6px; padding: 4px 10px; font-weight: 700;"
            )
            tip = f"NDI Aktif: {self.engine.ndi_output.resolved_name}"
        elif vcam_on:
            text = "LIVE: OBS VCam"
            style = (
                "background-color: #064e3b; color: #34d399; border: 1px solid #10b981;"
                "border-radius: 6px; padding: 4px 10px; font-weight: 700;"
            )
            tip = f"OBS Virtual Camera aktif ({self.engine.width}x{self.engine.height} @ {self.engine.fps}fps)"
        elif win_on:
            text = "LIVE: OBS Window"
            style = (
                "background-color: #172554; color: #60a5fa; border: 1px solid #3b82f6;"
                "border-radius: 6px; padding: 4px 10px; font-weight: 700;"
            )
            tip = "Tangkap jendela 'Video Switcher - Program Output (OBS Capture)' di OBS Window Capture"
        else:
            text = "OUTPUT: OFF"
            style = (
                "background-color: #1c2333; color: #94a3b8; border: 1px solid #2c364d;"
                "border-radius: 6px; padding: 4px 10px; font-weight: 700;"
            )
            tip = "Tidak ada output eksternal yang aktif"

        badge_key = (text, style, tip)
        if badge_key != self._last_badge_key:
            self._last_badge_key = badge_key
            self.output_badge.setText(text)
            self.output_badge.setStyleSheet(style)
            self.output_badge.setToolTip(tip)

    def _open_ndi_config(self) -> None:
        from .outputs import diagnose_ndi_environment

        dlg = QDialog(self)
        dlg.setWindowTitle("Pengaturan & Diagnostik Output NDI")
        dlg.resize(560, 400)
        layout = QVBoxLayout(dlg)
        form = QFormLayout()

        pgm_name_edit = QLineEdit(self.engine.ndi_output.stream_name)
        form.addRow("Nama Stream Program NDI:", pgm_name_edit)

        preset_row = QHBoxLayout()
        preset_std_btn = QPushButton("Default: Video Switcher (Program)")
        preset_ew_btn = QPushButton("Tanpa Kurung: Video Switcher Program")
        preset_std_btn.clicked.connect(
            lambda: (
                pgm_name_edit.setText("Video Switcher (Program)"),
                pvw_name_edit.setText("Video Switcher (Preview)"),
            )
        )
        preset_ew_btn.clicked.connect(
            lambda: (
                pgm_name_edit.setText("Video Switcher Program"),
                pvw_name_edit.setText("Video Switcher Preview"),
            )
        )
        preset_row.addWidget(preset_std_btn)
        preset_row.addWidget(preset_ew_btn)
        form.addRow("Preset Nama:", preset_row)

        resolved_lbl = QLabel(
            self.engine.ndi_output.resolved_name if self.engine.ndi_output.active else "(NDI belum aktif)"
        )
        resolved_lbl.setStyleSheet("color: #22c55e; font-weight: 600;")
        resolved_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Nama di OBS / EasyWorship:", resolved_lbl)

        pvw_ndi_chk = QCheckBox("Aktifkan NDI Output kedua untuk Preview (PVW)")
        pvw_ndi_chk.setChecked(self.engine.ndi_preview_output.active)
        form.addRow("", pvw_ndi_chk)

        pvw_name_edit = QLineEdit(self.engine.ndi_preview_output.stream_name)
        form.addRow("Nama Stream Preview NDI:", pvw_name_edit)

        conn_lbl = QLabel(f"{self.engine.ndi_output.get_connection_count()} receiver terhubung")
        form.addRow("Status Koneksi Program:", conn_lbl)
        layout.addLayout(form)

        diag_hdr = QHBoxLayout()
        diag_lbl = QLabel("Diagnostik NDI (mDNS, Access Manager, Firewall EasyWorship):")
        diag_lbl.setStyleSheet("color: #cbd5e1; font-weight: 600;")
        diag_btn = QPushButton("Jalankan Cek NDI")
        diag_hdr.addWidget(diag_lbl)
        diag_hdr.addStretch(1)
        diag_hdr.addWidget(diag_btn)
        layout.addLayout(diag_hdr)

        diag_box = QLabel("Klik 'Jalankan Cek NDI' untuk memeriksa visibilitas stream, grup NDI, dan Firewall.")
        diag_box.setWordWrap(True)
        diag_box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        diag_box.setStyleSheet(
            "background-color: #0b0e14; color: #cbd5e1; border: 1px solid #263147; "
            "border-radius: 6px; padding: 8px; font-size: 11px;"
        )
        layout.addWidget(diag_box)

        def _run_diag() -> None:
            diag_box.setText("Memeriksa NDI discovery & Windows Firewall...")
            QApplication.processEvents()
            res = diagnose_ndi_environment(
                resolved_name=self.engine.ndi_output.resolved_name,
                stream_name=pgm_name_edit.text().strip(),
            )
            lines = [
                f"DLL: {res['dll_path'] or '-'} ({res['ndi_version'] or 'unknown'})",
                f"NDI Groups -> Send: '{res['send_group'] or 'default'}' | Recv: '{res['recv_group'] or 'default'}'",
                f"Discovery Lokal: {'TERDETEKSI' if res['self_visible'] else 'BELUM TERDETEKSI'} "
                f"(total {len(res['discovered_sources'])} source NDI aktif)",
            ]
            if res["public_profiles"]:
                lines.append(f"Profil Jaringan Public: {', '.join(res['public_profiles'])} (disarankan ubah ke Private)")
            if res["issues"]:
                lines.append("Masalah Terdeteksi:")
                for issue in res["issues"]:
                    lines.append(f" - {issue}")
            else:
                lines.append("Semua cek lokal NDI & Firewall tampak normal.")
            diag_box.setText("\n".join(lines))

        diag_btn.clicked.connect(_run_diag)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.engine.ndi_output.set_stream_name(pgm_name_edit.text())
            self.engine.ndi_preview_output.set_stream_name(pvw_name_edit.text())
            if pvw_ndi_chk.isChecked():
                self.engine.ndi_preview_output.start()
            else:
                self.engine.ndi_preview_output.stop()
            self._update_output_badge()

    def _on_program_window_closed(self) -> None:
        if self.output_mode_combo.currentData() == "obs_window":
            off_idx = self.output_mode_combo.findData("off")
            if off_idx >= 0:
                self.output_mode_combo.blockSignals(True)
                self.output_mode_combo.setCurrentIndex(off_idx)
                self.output_mode_combo.blockSignals(False)
        self._update_output_badge()

    def _show_obs_guide(self) -> None:
        QMessageBox.information(
            self,
            "Cara Menghubungkan Output ke OBS & EasyWorship",
            "Gunakan dropdown 'Output' di bar atas untuk memilih output:\n\n"
            "1. NDI Output (OBS Studio):\n"
            "   - Di OBS Studio, klik '+' pada Sources -> pilih 'NDI™ Source'.\n"
            "   - Pilih Source Name: 'Video Switcher (Program)'.\n\n"
            "2. NDI Output di EasyWorship 7:\n"
            "   - Di EasyWorship, buka tab Media -> Feeds -> klik '+' -> pilih Input: NDI.\n"
            "   - Jika stream tidak muncul di EasyWorship:\n"
            "     a) Pastikan Windows Firewall TIDAK memblokir EasyWorship.exe / EasyWorshipHelper.exe\n"
            "        (izinkan Inbound pada Private & Public, atau ubah jaringan ke Private).\n"
            "     b) Jika menjalankan via 'video swicher.bat', izinkan python.exe di Firewall.\n"
            "     c) Gunakan tombol 'NDI Config -> Jalankan Cek NDI' untuk cek otomatis.\n\n"
            "3. OBS Virtual Camera (Alternatif langsung tanpa NDI):\n"
            "   - Pastikan Virtual Camera di OBS tidak sedang Start.\n"
            "   - Bisa dipilih di OBS ('OBS Virtual Camera') maupun di EasyWorship (Feeds -> Video).\n\n"
            "4. OBS Window Capture (Clean Feed):\n"
            "   - Jendela Program bersih akan terbuka untuk di-capture di OBS Window Capture.",
        )

    def _refresh_ui(self) -> None:
        self._ui_tick += 1
        pgm_seq = self.engine.get_program_seq()
        pvw_seq = self.engine.get_preview_seq()

        if pgm_seq != self._last_pgm_seq:
            self._last_pgm_seq = pgm_seq
            pgm_frame = self.engine.get_program_frame()
            self.pgm_canvas.set_frame(pgm_frame)
            if self.program_window is not None and self.program_window.isVisible():
                self.program_window.update_frame(pgm_frame)

        if pvw_seq != self._last_pvw_seq:
            self._last_pvw_seq = pvw_seq
            self.pvw_canvas.set_frame(self.engine.get_preview_frame())

        pgm_src = self.engine.get_source(self.engine.program_id)
        pvw_src = self.engine.get_source(self.engine.preview_id)
        self.pgm_canvas.set_badge(f"PGM: {pgm_src.label if pgm_src else '-'}")
        self.pvw_canvas.set_badge(f"PVW: {pvw_src.label if pvw_src else '-'}")

        # Update multiview cards (~10 fps for video thumbnails; tally/labels checked cheaply)
        update_mv_frames = (self._ui_tick % 3 == 0) or (self._ui_tick <= 2)
        update_status_labels = (self._ui_tick % 6 == 0) or (self._ui_tick <= 2)

        for idx, sid in enumerate(self.slot_ids, start=1):
            card = self.cards.get(sid)
            src = self.engine.get_source(sid)
            if card is None or src is None:
                continue

            if update_mv_frames:
                fseq = src.get_frame_seq()
                if fseq != card._last_frame_seq:
                    card._last_frame_seq = fseq
                    card.canvas.set_frame(src.get_frame())

            card.canvas.set_badge(f"IN {idx}: {src.label}")

            if update_status_labels:
                status_txt, src_fps = src.get_status()
                short_status = (
                    "LIVE"
                    if status_txt == "LIVE"
                    else (
                        "PAUSE"
                        if status_txt == "PAUSED"
                        else (
                            "END"
                            if status_txt == "ENDED"
                            else (
                                "MIN"
                                if status_txt == "MINIMIZED"
                                else ("CLOSED" if status_txt == "CLOSED" else ("PROT" if status_txt == "PROTECTED" else "WAIT"))
                            )
                        )
                    )
                )
                if isinstance(src, (CameraSource, VideoFileSource, WindowSource, NDIInputSource)):
                    iw, ih = src.get_input_size()
                    new_txt = f"{short_status} {ih}p {src_fps:.0f}f" if (iw > 0 and ih > 0) else f"{short_status} {src_fps:.0f}f"
                    if isinstance(src, VideoFileSource):
                        btn_txt = "Play" if src.is_paused() else "Pause"
                        if card.vid_play_btn.text() != btn_txt:
                            card.vid_play_btn.setText(btn_txt)
                else:
                    new_txt = f"{short_status} {src_fps:.0f}f"

                if new_txt != card._last_status_text:
                    card._last_status_text = new_txt
                    card.status_lbl.setText(new_txt)

                bucket = "live" if status_txt == "LIVE" else ("err" if status_txt in ("ERROR", "CLOSED") else "warn")
                if bucket != card._last_status_bucket:
                    card._last_status_bucket = bucket
                    if bucket == "live":
                        card.status_lbl.setStyleSheet("color: #34d399; font-size: 10px; font-weight: 600;")
                    elif bucket == "err":
                        card.status_lbl.setStyleSheet("color: #f87171; font-size: 10px; font-weight: 600;")
                    else:
                        card.status_lbl.setStyleSheet("color: #fbbf24; font-size: 10px; font-weight: 600;")

            if sid == self.engine.program_id:
                card.canvas.set_tally("#ef4444", "PGM", 2)
                card.set_tally_border("pgm")
            elif sid == self.engine.preview_id:
                card.canvas.set_tally("#10b981", "PVW", 2)
                card.set_tally_border("pvw")
            elif self.engine.pip_enabled and sid == self.engine.pip_source_id:
                card.canvas.set_tally("#3b82f6", "PiP", 2)
                card.set_tally_border("pip")
            else:
                card.canvas.set_tally("#1f2737", "", 1)
                card.set_tally_border("idle")

        if self._ui_tick % 10 == 0 or self._ui_tick <= 2:
            self._update_output_badge()
            out_fps = self.engine.get_output_fps()
            stats_txt = f"{self.engine.width}x{self.engine.height} @ {out_fps:.1f} fps"
            if stats_txt != self._last_stats_text:
                self._last_stats_text = stats_txt
                self.out_stats_lbl.setText(stats_txt)

    def closeEvent(self, event) -> None:
        self._ui_timer.stop()
        if self.program_window is not None:
            self.program_window.close()
        self.engine.stop()
        super().closeEvent(event)


def run_app() -> int:
    if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL, True)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setApplicationName("Video Switcher Studio")
    icon = _load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    win = MainWindow()
    win.show()
    return app.exec()
