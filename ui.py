"""
Floating Samurai Widget, Speech Bubble, and System Tray Integration.

This module provides a frameless, per-pixel transparent, always-on-top widget
pinned to the bottom-right corner. It is draggable (snaps back on release) and
pinned across virtual desktops on Windows. This allows the application to run
in the background alongside a system tray icon without a console window.
"""
from __future__ import annotations

import html
import logging
import os
from typing import Optional, List

# --- Qt Bindings Fallback ---
try:
    from PyQt6.QtCore import Qt, QTimer, QPoint, QRect, pyqtSignal, QObject, QUrl, QEvent
    from PyQt6.QtGui import QPixmap, QColor, QIcon, QFontMetrics, QAction, QTextCursor
    from PyQt6.QtWidgets import (
        QApplication, QWidget, QLabel, QSystemTrayIcon, QMenu, QVBoxLayout,
        QHBoxLayout, QComboBox, QLineEdit, QPushButton, QTextEdit
    )
    from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PyQt6.QtMultimediaWidgets import QVideoWidget
except ImportError:
    try:
        from PySide6.QtCore import Qt, QTimer, QPoint, QRect, Signal as pyqtSignal, QObject, QUrl, QEvent
        from PySide6.QtGui import QPixmap, QColor, QIcon, QFontMetrics, QAction, QTextCursor
        from PySide6.QtWidgets import (
            QApplication, QWidget, QLabel, QSystemTrayIcon, QMenu, QVBoxLayout,
            QHBoxLayout, QComboBox, QLineEdit, QPushButton, QTextEdit
        )
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
        from PySide6.QtMultimediaWidgets import QVideoWidget
    except ImportError as e:
        raise ImportError("Either PyQt6 or PySide6 must be installed to run this application.") from e

import config as C
import i18n

log = logging.getLogger("ui")

class Signals(QObject):
    """Custom signals for UI interactions."""
    mic_clicked = pyqtSignal()
    text_command_clicked = pyqtSignal()
    mic_settings_clicked = pyqtSignal()
    microphone_changed = pyqtSignal(object)
    lang_cycle = pyqtSignal()
    chat_opened = pyqtSignal()
    quit_app = pyqtSignal()


def cm_to_px(cm: float) -> int:
    """Convert centimeters to pixels based on the primary screen's DPI."""
    screen = QApplication.primaryScreen()
    dpi = screen.physicalDotsPerInch() if screen else 96.0
    dpi = dpi or 96.0
    return max(40, round(cm / 2.54 * dpi))


class Bubble(QWidget):
    """Transient speech/thought bubble drawn to the LEFT of the samurai."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint 
            | Qt.WindowType.Tool 
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self.lbl = QLabel(self)
        self.lbl.setWordWrap(True)
        self.lbl.setStyleSheet(
            "color: #f5efe6; "
            "background: rgba(20, 18, 24, 210); "
            "border: 1px solid rgba(200, 160, 90, 180); "
            "border-radius: 10px; "
            "padding: 8px 10px; "
            "font-size: 13px;"
        )

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_text(self, text: str, anchor: QRect, ms: int = 4500) -> None:
        """Display text in the bubble relative to an anchor rectangle."""
        self.lbl.setText(text)
        
        fm = QFontMetrics(self.lbl.font())
        # Calculate width with some padding, capped between 140 and 320
        text_width = fm.boundingRect(0, 0, 1000, 1000, Qt.TextFlag.TextWordWrap, text).width()
        w = min(320, max(140, text_width + 24))
        
        self.lbl.setFixedWidth(w)
        self.lbl.adjustSize()
        h = self.lbl.sizeHint().height() + 4
        
        self.setFixedSize(w + 4, h + 4)

        # Position to the left of the anchor
        x = anchor.left() - self.width() - 6
        y = anchor.top() + anchor.height() // 3

        # Keep within screen boundaries
        screen = QApplication.primaryScreen().availableGeometry()
        x = max(screen.left() + 4, min(x, screen.right() - self.width() - 4))
        y = max(screen.top() + 4, min(y, screen.bottom() - self.height() - 4))

        self.move(x, y)
        self.show()
        self.raise_()
        self._timer.start(ms)


class ChatWindow(QWidget):
    """Small Codex-like transcript for text, code, tool output and approvals."""

    message_submitted = pyqtSignal(str)
    approval_answered = pyqtSignal(bool)

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowTitle(f"{C.APP_NAME} — Chat / Agent")
        self.resize(720, 560)
        self.setStyleSheet("ChatWindow { background: #14141a; }")

        self.transcript = QTextEdit(self)
        self.transcript.setReadOnly(True)
        self.transcript.setStyleSheet(
            "QTextEdit { background: #101016; color: #d7d7d7; border-radius: 6px; "
            "font-family: Consolas, 'Courier New', monospace; font-size: 12px; }"
        )

        self.input = QLineEdit(self)
        self.input.setPlaceholderText(
            "Type a message, or 'code: ...' to force agent mode"
        )
        self.input.returnPressed.connect(self._submit)
        self.send_btn = QPushButton("Send", self)
        self.send_btn.clicked.connect(self._submit)
        self.clear_btn = QPushButton("Clear", self)
        self.clear_btn.clicked.connect(self.transcript.clear)

        self.yes_btn = QPushButton("Yes, allow", self)
        self.no_btn = QPushButton("No", self)
        self.yes_btn.clicked.connect(lambda: self._answer(True))
        self.no_btn.clicked.connect(lambda: self._answer(False))
        self.yes_btn.hide()
        self.no_btn.hide()

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.input, 1)
        row.addWidget(self.yes_btn)
        row.addWidget(self.no_btn)
        row.addWidget(self.send_btn)
        row.addWidget(self.clear_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self.transcript, 1)
        layout.addLayout(row)

        self.append(
            "system",
            "Talk to me here or click the samurai and speak. Type 'code:' to force "
            "agent mode, 'chat:' for conversation only, or 'work in <folder>' to "
            "choose the workspace.",
        )

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.append("you", text)
        self.message_submitted.emit(text)

    def _answer(self, approved: bool) -> None:
        self.yes_btn.hide()
        self.no_btn.hide()
        self.append("system", "Approved." if approved else "Declined.")
        self.approval_answered.emit(approved)

    def append(self, role: str, text: str) -> None:
        colors = {
            "you": "#8ecae6",
            "samurai": "#f5efe6",
            "system": "#c9a227",
            "tool": "#9e9e9e",
        }
        labels = {
            "you": "You",
            "samurai": "Samurai",
            "system": "System",
            "tool": "Tool",
        }
        color = colors.get(role, "#f5efe6")
        label = labels.get(role, role)
        body = html.escape(str(text)).replace("\n", "<br>")
        cursor = self.transcript.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.transcript.setTextCursor(cursor)
        self.transcript.insertHtml(
            f'<div style="margin-bottom:8px;">'
            f'<span style="color:{color};font-weight:bold;">{label}:</span> '
            f'<span style="color:#d7d7d7;">{body}</span></div>'
        )
        cursor = self.transcript.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.transcript.setTextCursor(cursor)
        self.transcript.ensureCursorVisible()

    def ask_approval(self, description: str) -> None:
        self.append(
            "system",
            f"Approval needed: {description}\nSay 'yes' or press Yes to allow.",
        )
        self.yes_btn.show()
        self.no_btn.show()
        self.show()
        self.raise_()
        self.activateWindow()

    def focus_input(self) -> None:
        self.show()
        self.raise_()
        self.input.setFocus()


class SamuraiWidget(QWidget):
    """Compact legacy-size video panel, microphone selector, and agent status."""

    CONTROLS_HEIGHT_CM = 2.1

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.sig = Signals()
        self.setWindowTitle(C.APP_NAME)

        screen = QApplication.primaryScreen()
        base_width = cm_to_px(C.AGENT_CM_W)
        base_height = cm_to_px(C.AGENT_CM_H)
        if screen is not None:
            available = screen.availableGeometry()
            scale = min(1.0, available.width() / base_width,
                        available.height() / base_height)
        else:
            scale = 1.0
        self.w = round(base_width * scale)
        self.h = round(base_height * scale)
        self.controls_height = round(cm_to_px(self.CONTROLS_HEIGHT_CM) * scale)
        self.setFixedSize(self.w, self.h)
        self.setStyleSheet("SamuraiWidget { background: #101016; }")

        idle = QPixmap(C.IDLE_IMAGE)
        if idle.isNull():
            idle = QPixmap(self.w, self.h - self.controls_height)
            idle.fill(QColor("#101016"))
        self.frames: List[QPixmap] = [idle]

        self._state = "idle"
        self._drag_off: Optional[QPoint] = None
        self._press_pos: Optional[QPoint] = None
        self.bubble = Bubble()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.video_widget = QVideoWidget(self)
        self.video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.video_widget.installEventFilter(self)
        layout.addWidget(self.video_widget, 1)

        self.idle_label = QLabel(self.video_widget)
        self.idle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.idle_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.idle_label.setStyleSheet("background: #101016;")
        self.idle_label.setPixmap(
            idle.scaled(
                self.video_widget.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.idle_label.show()

        controls = QWidget(self)
        controls.setFixedHeight(self.controls_height)
        controls.setStyleSheet("background: rgba(16, 16, 22, 245);")
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(8, 4, 8, 4)
        controls_layout.setSpacing(2)

        self.status_label = QLabel("Starting...", controls)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #f5efe6; font-size: 11px;")
        controls_layout.addWidget(self.status_label)

        self.microphone_combo = QComboBox(controls)
        self.microphone_combo.setStyleSheet("font-size: 10px;")
        self.microphone_combo.addItem("System default microphone", None)
        self.microphone_combo.currentIndexChanged.connect(self._microphone_changed)
        controls_layout.addWidget(self.microphone_combo)
        layout.addWidget(controls)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_output.setMuted(True)
        self.audio_output.setVolume(0.0)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.video_widget)
        self.player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.player.errorOccurred.connect(self._on_video_error)

        video_path = C.resource_path(os.path.join("assets", "agent_animation_2.mp4"))
        if os.path.isfile(video_path):
            self.player.setSource(QUrl.fromLocalFile(video_path))
        else:
            log.error("Startup animation not found: %s", video_path)
            self.set_status("Error: Startup animation file was not found.")

        self._snap_to_corner()
        if C.FLOAT_ABOVE_TASKBAR and C.PLATFORM == "win32":
            QTimer.singleShot(300, self._pin_all_desktops)

    def _microphone_changed(self, combo_index: int) -> None:
        device_index = self.microphone_combo.itemData(combo_index)
        self.sig.microphone_changed.emit(device_index)

    def set_microphones(
        self,
        devices: list[tuple[int, str]],
        selected_index: Optional[int],
        error: Optional[str] = None,
    ) -> None:
        self.microphone_combo.blockSignals(True)
        self.microphone_combo.clear()
        self.microphone_combo.addItem("System default microphone", None)
        for index, name in devices:
            self.microphone_combo.addItem(f"{index}: {name}", index)
        selected = self.microphone_combo.findData(selected_index)
        self.microphone_combo.setCurrentIndex(max(0, selected))
        self.microphone_combo.blockSignals(False)

        if error:
            self.set_status(f"Error: {error}")
        elif selected_index is not None:
            log.info("Microphone selector updated: index=%d", selected_index)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.video_widget:
            if event.type() == QEvent.Type.MouseButtonPress:
                self._handle_mouse_press(event)
                return True
            if event.type() == QEvent.Type.MouseMove:
                self._handle_mouse_move(event)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._handle_mouse_release(event)
                return True
        return super().eventFilter(watched, event)

    def _handle_mouse_press(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._drag_off = self._press_pos - self.frameGeometry().topLeft()
        elif event.button() == Qt.MouseButton.RightButton:
            self.sig.lang_cycle.emit()

    def _handle_mouse_move(self, event) -> None:
        if self._drag_off is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_off)

    def _handle_mouse_release(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            moved = False
            if self._press_pos is not None:
                delta = event.globalPosition().toPoint() - self._press_pos
                moved = delta.manhattanLength() > 4
            self._drag_off = None
            self._press_pos = None
            if not moved:
                self.sig.mic_clicked.emit()
            self._snap_to_corner(keep_y=True)

    def mousePressEvent(self, event) -> None:
        self._handle_mouse_press(event)

    def mouseMoveEvent(self, event) -> None:
        self._handle_mouse_move(event)

    def mouseReleaseEvent(self, event) -> None:
        self._handle_mouse_release(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.sig.mic_clicked.emit()

    def _geom(self) -> QRect:
        screen = QApplication.primaryScreen()
        return screen.availableGeometry() if screen else self.geometry()

    def _snap_to_corner(self, keep_y: bool = False) -> None:
        geometry = self._geom()
        margin = C.CORNER_MARGIN_PX
        x = geometry.right() - self.w - margin
        y = self.y() if keep_y else geometry.bottom() - self.h - margin
        y = max(geometry.top() + margin, min(y, geometry.bottom() - self.h - margin))
        self.move(x, y)

    def reflow(self) -> None:
        self._snap_to_corner()

    def set_status(self, status: str) -> None:
        self.status_label.setText(status)
        if status == "Processing..." or status == "Greeting...":
            self.set_state("think" if status == "Processing..." else "greeting")
        elif status == "Listening...":
            self.set_state("listen")
        elif status == "Done" or status.startswith("Error:"):
            self.set_state("idle")

    def set_state(self, state: str) -> None:
        self._state = state
        if state in ("greeting", "think"):
            if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                if self.player.duration() > 0 and self.player.position() >= self.player.duration():
                    self.player.setPosition(0)
                self.player.setLoops(QMediaPlayer.Loops.Infinite)
                self.idle_label.hide()
                self.player.play()
        else:
            self.player.pause()

    def notify(self, text: str) -> None:
        self.bubble.show_text(text, self.frameGeometry())

    def _on_playback_state_changed(self, state) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.idle_label.hide()

    def _on_video_error(self, error, error_string: str) -> None:
        log.error("Startup animation playback failed (%s): %s", error, error_string)
        self.idle_label.show()
        self.set_status(f"Error: Animation playback failed: {error_string}")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "idle_label"):
            self.idle_label.setGeometry(self.video_widget.rect())
            if not self.frames[0].isNull():
                self.idle_label.setPixmap(
                    self.frames[0].scaled(
                        self.video_widget.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )

    # ---------------- Windows: Pin across virtual desktops ----------------

    def _pin_all_desktops(self) -> None:
        try:
            import ctypes
            
            hwnd = int(self.winId())
            GWL_EXSTYLE = -20
            WS_EX_TOOLWINDOW = 0x80
            WS_EX_TOPMOST = 0x8
            WS_EX_NOACTIVATE = 0x08000000
            
            user32 = ctypes.windll.user32
            
            # Use Ptr variants on 64-bit Windows; fallback to non-Ptr on 32-bit
            if ctypes.sizeof(ctypes.c_void_p) == 8 and hasattr(user32, 'GetWindowLongPtrW'):
                style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
                set_long = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
            else:
                style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                set_long = user32.SetWindowLongW
                
            set_long(hwnd, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            log.info("Pinned topmost tool-window (cross-virtual-desktop friendly).")
        except Exception as e:
            log.debug("pin_all_desktops failed: %s", e)


def build_tray(
    app: QApplication, 
    widget: SamuraiWidget, 
    signals: Signals
) -> QSystemTrayIcon:
    """Build and configure the system tray icon and menu."""
    icon = QIcon(widget.frames[0]) if widget.frames and not widget.frames[0].isNull() else QIcon()
    tray = QSystemTrayIcon(icon, app)
    
    menu = QMenu()
    
    a_listen = QAction("🎙  Talk  (Ctrl+Alt+S)", menu)
    a_listen.triggered.connect(signals.mic_clicked.emit)

    a_chat = QAction("💬  Open chat / agent", menu)
    a_chat.triggered.connect(signals.chat_opened.emit)

    a_text_command = QAction("⌨  Type a command", menu)
    a_text_command.triggered.connect(signals.text_command_clicked.emit)
    
    a_mic_settings = QAction("🎤  Microphone privacy settings", menu)
    a_mic_settings.triggered.connect(signals.mic_settings_clicked.emit)
    
    a_lang = QAction("🌐  Cycle language  (Ctrl+Alt+L)", menu)
    a_lang.triggered.connect(signals.lang_cycle.emit)
    
    a_llm = QAction("🧠  LLM brain:  " + ("ON" if C.ENABLE_LLM_BRAIN else "OFF"), menu)
    a_llm.setEnabled(False)
    
    a_quit = QAction("✖  Quit  (Ctrl+Alt+Q)", menu)
    a_quit.triggered.connect(signals.quit_app.emit)
    
    menu.addAction(a_listen)
    menu.addAction(a_chat)
    menu.addAction(a_text_command)
    menu.addAction(a_mic_settings)
    menu.addAction(a_lang)
    menu.addSeparator()
    menu.addAction(a_llm)
    menu.addSeparator()
    menu.addAction(a_quit)
    
    tray.setContextMenu(menu)
    tray.setToolTip(f"{C.APP_NAME} — {i18n.say('greet', C.RT.lang)}")
    
    tray.activated.connect(
        lambda reason: signals.mic_clicked.emit() 
        if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray.show()
    else:
        log.warning("System tray not available on this desktop environment; running without tray icon.")
        
    return tray
