"""Entry point for YT Downloader."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from downloader import load_settings
from styles import get_stylesheet
from ui_mainwindow import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("YT Downloader")
    app.setStyle("Fusion")
    saved_theme = load_settings().get("theme", "system")
    app.setStyleSheet(get_stylesheet(saved_theme))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
