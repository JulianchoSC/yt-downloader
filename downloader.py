"""Qt/PySide6 backend wrapper around core_downloader for the Linux desktop app."""

from __future__ import annotations

import threading
from typing import Any

import yt_dlp
from PySide6.QtCore import QThread, Signal

from core_downloader import (  # noqa: F401
    AUDIO_CODEC_LIBS,
    CONFIG_DIR,
    CONTAINER_AUDIO_SUPPORT,
    DAVINCI_FPS_OPTIONS,
    EXPORT_PROFILES,
    FPS_RATIONAL_MAP,
    SETTINGS_FILE,
    DownloadCancelledError,
    DownloadConfig,
    DownloadedFileItem,
    MediaCompatibilityPostProcessor,
    MediaProbeInfo,
    VideoInfo,
    analyze_video_url,
    build_ffmpeg_cfr_command,
    build_ffmpeg_davinci_command,
    build_ydl_options,
    download_video,
    format_bytes,
    format_duration,
    format_views,
    fps_to_ffmpeg_expr,
    get_compatible_audio_formats,
    get_default_download_dir,
    has_ffmpeg,
    has_ffprobe,
    is_valid_url,
    list_downloaded_files,
    load_settings,
    needs_davinci_transcode,
    normalize_url,
    parse_frame_rate,
    probe_video_media,
    resolve_target_fps,
    save_settings,
    snap_to_standard_fps,
)


class VideoAnalyzerWorker(QThread):
    """Background Qt worker that extracts video metadata and thumbnail."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, url: str, allow_playlist: bool = False) -> None:
        super().__init__()
        self.url = normalize_url(url)
        self.allow_playlist = allow_playlist

    def run(self) -> None:
        try:
            video_info = analyze_video_url(
                self.url,
                allow_playlist=self.allow_playlist,
                fetch_thumbnail=True,
            )
            self.finished_ok.emit(video_info)
        except yt_dlp.utils.DownloadError as exc:
            self.failed.emit(f"No se pudo analizar el vídeo: {exc}")
        except Exception as exc:
            self.failed.emit(f"Error inesperado al analizar: {exc}")


class DownloadWorker(QThread):
    """Background Qt worker that downloads and processes media using core_downloader."""

    progress_changed = Signal(float, str, str, str)  # percent, downloaded/total, speed, eta
    status_changed = Signal(str)
    log_message = Signal(str)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, config: DownloadConfig) -> None:
        super().__init__()
        self.config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Request cancellation of the active download or FFmpeg conversion."""
        self._cancel_event.set()

    def run(self) -> None:
        try:
            files = download_video(
                self.config,
                progress_cb=self.progress_changed.emit,
                status_cb=self.status_changed.emit,
                log_cb=self.log_message.emit,
                cancel_event=self._cancel_event,
            )
            if self._cancel_event.is_set():
                self.failed.emit("Descarga cancelada por el usuario.")
                return

            output_target = files[0] if len(files) == 1 else self.config.output_dir
            self.finished_ok.emit(output_target)
        except DownloadCancelledError:
            self.status_changed.emit("Cancelado")
            self.failed.emit("Descarga cancelada por el usuario.")
        except yt_dlp.utils.DownloadError as exc:
            msg = str(exc)
            if "Descarga cancelada" in msg or "cancelada" in msg.lower():
                self.status_changed.emit("Cancelado")
                self.failed.emit("Descarga cancelada por el usuario.")
            else:
                self.status_changed.emit("Error en la descarga")
                self.failed.emit(f"Error de yt-dlp: {msg}")
        except Exception as exc:
            self.status_changed.emit("Error inesperado")
            self.failed.emit(f"Error inesperado: {exc}")
