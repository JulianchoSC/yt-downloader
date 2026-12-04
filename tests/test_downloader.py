"""Unit, integration (FFprobe/FFmpeg), and GUI smoke tests for YT Downloader."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication

from core_downloader import (
    DownloadConfig,
    MediaCompatibilityPostProcessor,
    MediaProbeInfo,
    build_ffmpeg_cfr_command,
    build_ffmpeg_davinci_command,
    build_ydl_options,
    format_bytes,
    format_duration,
    format_views,
    fps_to_ffmpeg_expr,
    has_ffmpeg,
    has_ffprobe,
    is_valid_url,
    list_downloaded_files,
    needs_davinci_transcode,
    normalize_url,
    parse_frame_rate,
    probe_video_media,
    snap_to_standard_fps,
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

    def test_fps_helpers(self) -> None:
        self.assertAlmostEqual(parse_frame_rate("30000/1001"), 29.97002997, places=4)
        self.assertEqual(parse_frame_rate("0/0"), 0.0)
        self.assertEqual(snap_to_standard_fps(29.97), "29.97")
        self.assertEqual(snap_to_standard_fps(60.2), "60")
        self.assertEqual(snap_to_standard_fps(23.98), "23.976")
        self.assertEqual(fps_to_ffmpeg_expr("23.976"), "24000/1001")
        self.assertEqual(fps_to_ffmpeg_expr("29.97"), "30000/1001")
        self.assertEqual(fps_to_ffmpeg_expr("60"), "60")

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
        opts = build_ydl_options(cfg, ffmpeg_available=True)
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
        opts = build_ydl_options(cfg, ffmpeg_available=True)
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
        opts = build_ydl_options(cfg, ffmpeg_available=True)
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
        opts = build_ydl_options(cfg, ffmpeg_available=True)
        self.assertNotIn("postprocessor_args", opts)

    def test_build_ydl_options_davinci_profile(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="video_audio",
            resolution="1080",
            export_profile="davinci_resolve",
            davinci_fps="30",
        )
        opts = build_ydl_options(cfg, ffmpeg_available=True)
        self.assertEqual(opts["merge_output_format"], "mp4")
        self.assertIn("bestvideo[height<=1080][vcodec^=avc1]", opts["format"])

    def test_build_ydl_options_android_no_ffmpeg(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="audio_only",
            audio_format="aac",
        )
        opts = build_ydl_options(cfg, ffmpeg_available=False)
        self.assertNotIn("postprocessors", opts)
        self.assertIn("bestaudio[ext=m4a]", opts["format"])

        cfg_va = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp/yt_test",
            mode="video_audio",
            resolution="720",
        )
        opts_va = build_ydl_options(cfg_va, ffmpeg_available=False)
        self.assertNotIn("merge_output_format", opts_va)
        self.assertIn("[vcodec!=none][acodec!=none]", opts_va["format"])

    def test_needs_davinci_transcode_logic(self) -> None:
        cfg = DownloadConfig(
            url="https://www.youtube.com/watch?v=test",
            output_dir="/tmp",
            mode="video_audio",
            export_profile="davinci_resolve",
            davinci_fps="30",
        )
        compliant = MediaProbeInfo(
            file_path="/tmp/ok.mp4",
            video_codec="h264",
            pix_fmt="yuv420p",
            audio_codec="aac",
            detected_fps=30.0,
            is_vfr=False,
        )
        should, reasons = needs_davinci_transcode(compliant, cfg)
        self.assertFalse(should)
        self.assertEqual(reasons, [])

        av1_vfr = MediaProbeInfo(
            file_path="/tmp/bad.webm",
            video_codec="av1",
            pix_fmt="yuv420p10le",
            audio_codec="opus",
            detected_fps=25.0,
            is_vfr=True,
            vfr_reason="r_frame_rate != avg_frame_rate",
        )
        should, reasons = needs_davinci_transcode(av1_vfr, cfg)
        self.assertTrue(should)
        self.assertGreaterEqual(len(reasons), 5)

    def test_build_ffmpeg_commands(self) -> None:
        cmd = build_ffmpeg_davinci_command(
            input_path="/tmp/in.webm",
            output_path="/tmp/out.mp4",
            target_fps="29.97",
            include_audio=True,
            audio_quality="256",
            width=853,
            height=480,
        )
        self.assertIn("libx264", cmd)
        self.assertIn("yuv420p", cmd)
        self.assertIn("aac", cmd)
        self.assertIn("256k", cmd)
        self.assertIn("-fps_mode", cmd)
        self.assertIn("cfr", cmd)
        vf_idx = cmd.index("-vf") + 1
        self.assertIn("fps=30000/1001", cmd[vf_idx])
        self.assertIn("scale=trunc(iw/2)*2:trunc(ih/2)*2", cmd[vf_idx])

        cfr_cmd = build_ffmpeg_cfr_command("/tmp/in.mp4", "/tmp/out.mp4", "60", include_audio=True)
        self.assertIn("-c:a", cfr_cmd)
        self.assertIn("copy", cfr_cmd)
        self.assertIn("cfr", cfr_cmd)

    def test_list_downloaded_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "video.mp4").write_bytes(b"1234")
            (Path(tmp) / "song.m4a").write_bytes(b"123456")
            (Path(tmp) / "partial.mp4.part").write_bytes(b"99")
            (Path(tmp) / ".hidden.mp4").write_bytes(b"99")
            items = list_downloaded_files(tmp)
            names = {i.name for i in items}
            self.assertEqual(names, {"video.mp4", "song.m4a"})
            types = {i.name: i.media_type for i in items}
            self.assertEqual(types["video.mp4"], "video")
            self.assertEqual(types["song.m4a"], "audio")


@unittest.skipUnless(has_ffmpeg() and has_ffprobe(), "Requires ffmpeg and ffprobe installed")
class TestFFprobeAndDaVinciIntegration(unittest.TestCase):
    def test_davinci_profile_converts_vp9_opus_webm_to_h264_yuv420p_aac_cfr_mp4(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_webm = os.path.join(tmp, "sample.webm")
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=1.5:size=320x240:rate=25",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1.5",
                    "-c:v",
                    "libvpx-vp9",
                    "-b:v",
                    "200k",
                    "-c:a",
                    "libopus",
                    src_webm,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            cfg = DownloadConfig(
                url="https://www.youtube.com/watch?v=test",
                output_dir=tmp,
                mode="video_audio",
                export_profile="davinci_resolve",
                davinci_fps="24",
                audio_quality="192",
            )
            pp = MediaCompatibilityPostProcessor(cfg)
            info = {"filepath": src_webm, "ext": "webm"}
            pp.run(info)

            out_mp4 = info["filepath"]
            self.assertTrue(out_mp4.endswith(".mp4"))
            self.assertTrue(os.path.isfile(out_mp4))

            probed = probe_video_media(out_mp4)
            self.assertIsNotNone(probed)
            assert probed is not None
            self.assertEqual(probed.video_codec, "h264")
            self.assertEqual(probed.pix_fmt, "yuv420p")
            self.assertEqual(probed.audio_codec, "aac")
            self.assertFalse(probed.is_vfr)
            self.assertAlmostEqual(probed.detected_fps, 24.0, delta=0.1)

    def test_vfr_detection_and_auto_cfr_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Generate a genuinely VFR clip by concatenating 15fps and 45fps segments into a Matroska container
            seg1 = os.path.join(tmp, "s1.mkv")
            seg2 = os.path.join(tmp, "s2.mkv")
            vfr_file = os.path.join(tmp, "vfr_clip.mkv")
            concat_txt = os.path.join(tmp, "list.txt")

            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=1.2:size=320x240:rate=15",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", seg1,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=1.2:size=320x240:rate=45",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", seg2,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            Path(concat_txt).write_text(f"file '{seg1}'\nfile '{seg2}'\n", encoding="utf-8")
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt,
                    "-c", "copy", vfr_file,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

            before = probe_video_media(vfr_file)
            self.assertIsNotNone(before)
            assert before is not None
            self.assertTrue(before.is_vfr, f"Expected VFR to be detected, got: {before}")

            cfg = DownloadConfig(
                url="https://www.youtube.com/watch?v=test",
                output_dir=tmp,
                mode="video_only",
                video_format="mkv",
                export_profile="standard",
                auto_fix_vfr=True,
            )
            pp = MediaCompatibilityPostProcessor(cfg)
            info = {"filepath": vfr_file, "ext": "mkv"}
            pp.run(info)

            after = probe_video_media(vfr_file)
            self.assertIsNotNone(after)
            assert after is not None
            self.assertFalse(after.is_vfr, f"Expected CFR after conversion, got: {after}")


class TestMainWindowGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK_STYLESHEET)

    def test_window_instantiation_and_mode_toggles(self) -> None:
        win = MainWindow()
        self.assertEqual(win.windowTitle(), "YT Downloader")

        # Ensure standard profile first
        win.export_profile_combo.setCurrentIndex(win.export_profile_combo.findData("standard"))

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

        # DaVinci Resolve Compatible profile locks overridden fields & enables FPS selector
        win.export_profile_combo.setCurrentIndex(win.export_profile_combo.findData("davinci_resolve"))
        self.assertTrue(win.davinci_fps_combo.isEnabled())
        self.assertFalse(win.video_format_combo.isEnabled())
        self.assertFalse(win.video_codec_combo.isEnabled())
        self.assertFalse(win.audio_format_combo.isEnabled())
        self.assertTrue(win.resolution_combo.isEnabled())
        self.assertTrue(win.audio_quality_combo.isEnabled())
        self.assertFalse(win.davinci_info_label.isHidden())

        # Restoring standard profile restores original options
        win.export_profile_combo.setCurrentIndex(win.export_profile_combo.findData("standard"))
        self.assertFalse(win.davinci_fps_combo.isEnabled())
        self.assertTrue(win.video_format_combo.isEnabled())
        self.assertTrue(win.video_codec_combo.isEnabled())
        self.assertTrue(win.audio_format_combo.isEnabled())

        win.close()


if __name__ == "__main__":
    unittest.main()
