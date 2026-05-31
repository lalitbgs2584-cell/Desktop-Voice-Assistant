import sys
import threading
import json
import pyaudio
from PyQt6.QtWidgets import QSystemTrayIcon, QMenu
from PyQt6.QtGui import QIcon
import vosk
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import (
    Qt, QTimer, QPropertyAnimation, QEasingCurve,
    QPoint, pyqtSignal, QObject, QRect
)
from PyQt6.QtGui import QPainter, QColor, QFont, QPainterPath, QFontMetrics

# ─── Config ───────────────────────────────────────────────────────────────────

MODEL_PATH   = "./vosk-model-small-en-us-0.15"   # path to downloaded vosk model
WAKE_WORDS   = ["hey klaus", "hey class", "a class", "hey close"]  # phonetic variants
WINDOW_WIDTH  = 380
WINDOW_HEIGHT = 60
SCREEN_TOP_PAD = 20

# ─── Thread-safe signals ──────────────────────────────────────────────────────

class KlausSignals(QObject):
    wake  = pyqtSignal()
    sleep = pyqtSignal()

signals = KlausSignals()

# ─── Pill Widget ──────────────────────────────────────────────────────────────

class KlausPill(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint  |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(WINDOW_WIDTH, WINDOW_HEIGHT)

        self.listening   = False
        self.transcript  = ""
        self.bar_heights = [3.0, 3.0, 3.0, 3.0, 3.0]
        self.dot_opacity = 60
        self.dot_dir     = -1
        self.anim_frame  = 0

        screen = QApplication.primaryScreen().geometry()
        self.move((screen.width() - WINDOW_WIDTH) // 2, SCREEN_TOP_PAD)

        self.bar_timer = QTimer(self)
        self.bar_timer.timeout.connect(self._animate_bars)
        self.bar_timer.start(50)

        self.dot_timer = QTimer(self)
        self.dot_timer.timeout.connect(self._breathe_dot)
        self.dot_timer.start(30)

        signals.wake.connect(self.on_wake)
        signals.sleep.connect(self.on_sleep)

        self.hide()

    def on_wake(self):
        self.listening  = True
        self.transcript = ""
        self.show()
        self.raise_()
        self._slide_in()
        self.update()

    def on_sleep(self):
        self.listening = False
        self._slide_out()

    def set_transcript(self, text):
        self.transcript = text
        self.update()

    def _slide_in(self):
        screen = QApplication.primaryScreen().geometry()
        x = (screen.width() - WINDOW_WIDTH) // 2
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setStartValue(QPoint(x, -WINDOW_HEIGHT))
        anim.setEndValue(QPoint(x, SCREEN_TOP_PAD))
        anim.setDuration(320)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._anim = anim

    def _slide_out(self):
        screen = QApplication.primaryScreen().geometry()
        x = (screen.width() - WINDOW_WIDTH) // 2
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setStartValue(self.pos())
        anim.setEndValue(QPoint(x, -WINDOW_HEIGHT))
        anim.setDuration(280)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)
        anim.finished.connect(self.hide)
        anim.start()
        self._anim = anim

    def _animate_bars(self):
        import math, random
        self.anim_frame += 1
        if self.listening:
            for i in range(5):
                phase  = self.anim_frame * 0.2 + i * 1.1
                target = 4 + abs(math.sin(phase)) * 14 + random.randint(0, 4)
                self.bar_heights[i] += (target - self.bar_heights[i]) * 0.3
        else:
            for i in range(5):
                self.bar_heights[i] += (3 - self.bar_heights[i]) * 0.15
        self.update()

    def _breathe_dot(self):
        if self.listening:
            self.dot_opacity += self.dot_dir * 4
            if self.dot_opacity <= 40:  self.dot_dir =  1
            if self.dot_opacity >= 230: self.dot_dir = -1
        else:
            self.dot_opacity = 60
        self.update()

    def paintEvent(self, _):
        import time
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        r      = self.rect()
        radius = r.height() / 2.0

        # Pill bg
        pill = QPainterPath()
        pill.addRoundedRect(0.0, 0.0, float(r.width()), float(r.height()), radius, radius)
        p.fillPath(pill, QColor("#111111"))
        p.setPen(QColor("#2a2a2a"))
        p.drawPath(pill)

        # Dot
        dot_alpha = self.dot_opacity if self.listening else 60
        p.setBrush(QColor(255, 255, 255, dot_alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRect(18, (WINDOW_HEIGHT - 8) // 2, 8, 8))

        # Bars
        bar_color = QColor(255, 255, 255, 210 if self.listening else 35)
        p.setBrush(bar_color)
        bx = 38
        for h in self.bar_heights:
            h = max(3, int(h))
            by = (WINDOW_HEIGHT - h) // 2
            bp = QPainterPath()
            bp.addRoundedRect(float(bx), float(by), 3.0, float(h), 1.5, 1.5)
            p.fillPath(bp, bar_color)
            bx += 6

        # Divider
        div_x = bx + 4
        p.setPen(QColor("#2c2c2c"))
        p.drawLine(div_x, 14, div_x, WINDOW_HEIGHT - 14)

        # Text
        tx   = div_x + 14
        font = QFont("SF Pro Display, Helvetica Neue, Arial", 13)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        fm = QFontMetrics(font)

        if self.listening:
            p.setPen(QColor("#ffffff"))
            cursor  = "|" if int(time.time() * 2) % 2 == 0 else " "
            display = self.transcript + cursor
            p.drawText(tx, 0, WINDOW_WIDTH - tx - 50, WINDOW_HEIGHT,
                       Qt.AlignmentFlag.AlignVCenter, display)

            # X button
            p.setPen(QColor("#555555"))
            p.drawText(WINDOW_WIDTH - 38, 0, 24, WINDOW_HEIGHT,
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter, "✕")
        else:
            p.setPen(QColor("#444444"))
            p.drawText(tx, 0, fm.horizontalAdvance("say "), WINDOW_HEIGHT,
                       Qt.AlignmentFlag.AlignVCenter, "say ")
            off = fm.horizontalAdvance("say ")
            p.setPen(QColor("#888888"))
            p.drawText(tx + off, 0, fm.horizontalAdvance("hey klaus"), WINDOW_HEIGHT,
                       Qt.AlignmentFlag.AlignVCenter, "hey klaus")
            off += fm.horizontalAdvance("hey klaus")
            p.setPen(QColor("#444444"))
            p.drawText(tx + off, 0, fm.horizontalAdvance(" to wake"), WINDOW_HEIGHT,
                       Qt.AlignmentFlag.AlignVCenter, " to wake")

        p.end()

    def mousePressEvent(self, event):
        if event.position().x() > WINDOW_WIDTH - 50:
            self.on_sleep()

# ─── Vosk Wake Word Listener ──────────────────────────────────────────────────

def audio_thread(pill: KlausPill):
    import os

    if not os.path.exists(MODEL_PATH):
        print(f"[Klaus] Model not found at '{MODEL_PATH}'")
        print("[Klaus] Download it:")
        print("  wget https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip")
        print("  unzip vosk-model-small-en-us-0.15.zip")
        print("[Klaus] Falling back to demo mode — press Enter to trigger")
        _demo_mode(pill)
        return

    vosk.SetLogLevel(-1)
    model  = vosk.Model(MODEL_PATH)
    rec    = vosk.KaldiRecognizer(model, 16000)

    pa     = pyaudio.PyAudio()
    stream = pa.open(
        format=pyaudio.paInt16,
        channels=1,
        rate=16000,
        input=True,
        frames_per_buffer=4096
    )

    print("[Klaus] Ready — say 'Hey Klaus' to wake")

    awake = False

    while True:
        data = stream.read(4096, exception_on_overflow=False)

        if rec.AcceptWaveform(data):
            result = json.loads(rec.Result())
            text   = result.get("text", "").lower().strip()

            if not text:
                continue

            print(f"[Klaus] Heard: {text}")

            if not awake:
                if any(w in text for w in WAKE_WORDS):
                    print("[Klaus] Wake word detected!")
                    awake = True
                    signals.wake.emit()
                    QTimer.singleShot(200, lambda: pill.set_transcript("Hello! How can I help?"))
                    QTimer.singleShot(3500, lambda: _sleep(pill))
                    def reset_awake():
                        nonlocal awake
                        awake = False
                    QTimer.singleShot(4000, reset_awake)

def _sleep(pill):
    signals.sleep.emit()

def _demo_mode(pill):
    while True:
        input("\n[Demo] Press Enter to simulate 'Hey Klaus'... ")
        signals.wake.emit()
        QTimer.singleShot(200, lambda: pill.set_transcript("Hello! How can I help?"))
        QTimer.singleShot(3500, lambda: signals.sleep.emit())

# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    app  = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    pill = KlausPill()
    tray = QSystemTrayIcon()
    tray.setIcon(QIcon("icon.png"))  
    tray.setVisible(True)
    
    menu = QMenu()
    menu.addAction("Quit Klaus", app.quit)
    tray.setContextMenu(menu)

    t = threading.Thread(target=audio_thread, args=(pill,), daemon=True)
    t.start()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()