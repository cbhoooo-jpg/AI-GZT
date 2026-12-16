# -*- coding: utf-8 -*-
"""Qt 主线程截图选区（替代 Tkinter 截图，避免 Tcl 跨线程崩溃）。"""
import mss
from PIL import Image


def capture_selection():
    """抓取虚拟屏幕并弹出 Qt 选框；返回选区 PIL.Image，取消返回 None。必须在 GUI 主线程调用。"""
    from PySide6.QtCore import Qt, QRect
    from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QPen
    from PySide6.QtWidgets import QApplication, QDialog

    with mss.mss() as sct:
        mon = sct.monitors[0]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    app = QApplication.instance()
    if app is None:
        return None

    class _Selector(QDialog):
        def __init__(self, pil, monitor):
            super().__init__()
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setCursor(Qt.CrossCursor)
            self.setGeometry(int(monitor["left"]), int(monitor["top"]),
                             int(monitor["width"]), int(monitor["height"]))
            qimg = QImage(pil.tobytes("raw", "RGB"), pil.width, pil.height,
                          pil.width * 3, QImage.Format_RGB888).copy()
            self._pix = QPixmap.fromImage(qimg)
            self._origin = None
            self._current = None
            self._rect = None

        def paintEvent(self, event):
            p = QPainter(self)
            p.drawPixmap(self.rect(), self._pix)
            p.fillRect(self.rect(), QColor(0, 0, 0, 120))
            if self._origin is not None and self._current is not None:
                r = QRect(self._origin, self._current).normalized()
                if r.width() > 0 and r.height() > 0:
                    p.drawPixmap(r, self._pix, r)
                    p.setPen(QPen(QColor("#1677ff"), 2))
                    p.drawRect(r)
            p.end()

        def mousePressEvent(self, event):
            if event.button() == Qt.LeftButton:
                self._origin = event.position().toPoint()
                self._current = self._origin
                self.update()

        def mouseMoveEvent(self, event):
            if self._origin is not None and (event.buttons() & Qt.LeftButton):
                self._current = event.position().toPoint()
                self.update()

        def mouseReleaseEvent(self, event):
            if event.button() == Qt.LeftButton and self._origin is not None:
                self._current = event.position().toPoint()
                r = QRect(self._origin, self._current).normalized()
                if r.width() >= 10 and r.height() >= 10:
                    self._rect = (r.x(), r.y(), r.width(), r.height())
                    self.accept()
                else:
                    self.reject()
            self.update()

        def keyPressEvent(self, event):
            if event.key() == Qt.Key_Escape:
                self.reject()
            elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._rect = (0, 0, self.width(), self.height())
                self.accept()

    dlg = _Selector(img, mon)
    dlg.setModal(True)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    dlg.exec()
    if not dlg._rect:
        return None
    x, y, w, h = dlg._rect
    return img.crop((x, y, x + w, y + h))
