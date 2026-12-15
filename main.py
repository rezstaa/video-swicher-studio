"""Entry point for Video Switcher Studio."""

import sys

from switcher.ui import run_app


def _run_smoke_test() -> int:
    import os
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from switcher.ui import MainWindow

    if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL, True)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.show()
    for _ in range(15):
        app.processEvents()
        time.sleep(0.05)
    win._refresh_ui()
    assert len(win.cards) == 5, f"Expected 5 cards, got {len(win.cards)}"
    assert len(win.monitors) >= 1, "No monitors detected"
    win.close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    if "--smoke-test" in sys.argv:
        raise SystemExit(_run_smoke_test())
    raise SystemExit(run_app())
