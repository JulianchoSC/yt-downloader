"""Unit and GUI smoke tests for YT Downloader."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication

from downloader import (
    DownloadConfig,
    build_ydl_options,
    format_bytes,
    format_duration,
    format_views,
    is_valid_url,
    normalize_url,
)
from styles import DARK_STYLESHEET
from ui_mainwindow import MainWindow


class TestDownloaderHelpers(unittest.TestCase):
    def test_url_normalization_and_validation(self) -> None:
        self.assertEqual(normalize_url("  youtube.com/watch?v=123  "), "https://youtube.com/watch?v=123")
        self.assertTrue(is_valid_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_valid_url("youtu.be/dQw4w9WgXcQ"))
        self.assertFalse(is_valid_url(""))
        self.assertFalse(is_valid_url("   "))
        self.assertFalse(is_valid_url("not_a_url"))

    def test_formatters(self) -> None:
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3661), "1:01:01")
        self.assertEqual(format_duration(None), "En vivo / Desconocida")
        self.assertEqual(format_bytes(1024), "1.0 KB")
        self.assertEqual(format_bytes(None), "—")
        self.assertEqual(format_views(1_500_000), "1.5 M vistas")
        self.assertEqual(format_views(2500), "2.5 K vistas")
        self.assertEqual(format_views(42), "42 vistas")

    def test_build_ydl_options_video_audio_with_codec_and_audio_transcode(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="video_audio",
            resolution="1080",
            video_format="mkv",
            video_codec="avc1",
            audio_format="mp3",
            audio_quality="320",
        )
        opts = build_ydl_options(cfg)
        self.assertTrue(opts["noplaylist"])
        self.assertEqual(opts["merge_output_format"], "mkv")
        self.assertIn("[height<=1080][vcodec^=avc1]", opts["format"])
        self.assertEqual(
            opts["postprocessor_args"]["merger"],
            ["-c:v", "copy", "-c:a", "libmp3lame", "-b:a", "320k"],
        )

    def test_build_ydl_options_audio_only(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="audio_only",
            audio_format="aac",
            audio_quality="256",
        )
        opts = build_ydl_options(cfg)
        self.assertEqual(opts["format"], "bestaudio/best")
        self.assertEqual(
            opts["postprocessors"],
            [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "m4a",
                    "preferredquality": "256",
                }
            ],
        )

    def test_build_ydl_options_video_only(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="video_only",
            resolution="720",
            video_format="webm",
            video_codec="vp9",
        )
        opts = build_ydl_options(cfg)
        self.assertIn("[height<=720][vcodec~='^(vp9|vp09)']", opts["format"])
        self.assertEqual(opts["postprocessors"][0]["key"], "FFmpegVideoRemuxer")
        self.assertEqual(opts["postprocessors"][0]["preferedformat"], "webm")

    def test_build_ydl_options_incompatible_container_audio_skips_merger_transcode(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="video_audio",
            resolution="1080",
            video_format="webm",
            video_codec="auto",
            audio_format="mp3",
            audio_quality="192",
        )
        opts = build_ydl_options(cfg)
        self.assertNotIn("postprocessor_args", opts)


class TestMainWindowGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK_STYLESHEET)

    def test_window_instantiation_and_mode_toggles(self) -> None:
        win = MainWindow()
        self.assertEqual(win.windowTitle(), "YT Downloader")

        # Audio only disables video controls
        idx_audio = win.mode_combo.findData("audio_only")
        win.mode_combo.setCurrentIndex(idx_audio)
        self.assertFalse(win.resolution_combo.isEnabled())
        self.assertFalse(win.video_format_combo.isEnabled())
        self.assertFalse(win.video_codec_combo.isEnabled())
        self.assertTrue(win.audio_format_combo.isEnabled())

        # Video only disables audio controls
        idx_video = win.mode_combo.findData("video_only")
        win.mode_combo.setCurrentIndex(idx_video)
        self.assertTrue(win.resolution_combo.isEnabled())
        self.assertFalse(win.audio_format_combo.isEnabled())
        self.assertFalse(win.audio_quality_combo.isEnabled())

        # Video + Audio with incompatible webm + mp3 shows warning
        idx_va = win.mode_combo.findData("video_audio")
        win.mode_combo.setCurrentIndex(idx_va)
        win.video_format_combo.setCurrentIndex(win.video_format_combo.findData("webm"))
        win.audio_format_combo.setCurrentIndex(win.audio_format_combo.findData("mp3"))
        self.assertFalse(win.compat_warning_label.isHidden())

        win.close()


if __name__ == "__main__":
    unittest.main()
