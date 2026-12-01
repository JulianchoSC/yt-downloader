"""Backend module for YouTube video analysis and downloading via yt-dlp."""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp
from PySide6.QtCore import QThread, Signal


CONFIG_DIR = Path.home() / ".config" / "yt_downloader"
SETTINGS_FILE = CONFIG_DIR / "settings.json"

AUDIO_CODEC_LIBS = {
    "aac": ("aac", True),
    "mp3": ("libmp3lame", True),
    "opus": ("libopus", True),
    "vorbis": ("libvorbis", True),
    "flac": ("flac", False),
    "wav": ("pcm_s16le", False),
}

CONTAINER_AUDIO_SUPPORT = {
    "mp4": {"auto", "aac", "mp3", "opus"},
    "mkv": {"auto", "aac", "mp3", "opus", "vorbis", "flac", "wav"},
    "webm": {"auto", "opus", "vorbis"},
    "mov": {"auto", "aac", "mp3", "wav"},
}


class DownloadCancelledError(Exception):
    """Raised when the user cancels an active download."""


@dataclass
class DownloadConfig:
    """User-selected configuration for a download."""

    url: str
    output_dir: str
    mode: str = "video_audio"  # "video_audio", "audio_only", "video_only"
    resolution: str = "best"   # "best", "2160", "1440", "1080", "720", "480", "360", "240", "144"
    video_format: str = "mp4"  # "mp4", "mkv", "webm", "mov"
    video_codec: str = "auto"  # "auto", "avc1", "hevc", "vp9", "av01"
    audio_format: str = "auto" # "auto", "aac", "mp3", "opus", "flac", "wav", "vorbis"
    audio_quality: str = "192" # "0" (best), "320", "256", "192", "128"
    allow_playlist: bool = False


@dataclass
class VideoInfo:
    """Metadata extracted from a YouTube URL."""

    title: str
    channel: str
    duration_str: str
    view_count_str: str
    thumbnail_bytes: bytes = b""
    available_resolutions: list[int] = field(default_factory=list)
    available_codecs: list[str] = field(default_factory=list)
    is_playlist: bool = False
    playlist_count: int = 0


def get_default_download_dir() -> str:
    """Return the default download directory for the current user."""
    for candidate in (Path.home() / "Descargas", Path.home() / "Downloads", Path.home()):
        if candidate.exists() and candidate.is_dir():
            return str(candidate)
    return str(Path.home())


def load_settings() -> dict[str, Any]:
    """Load persisted user settings from disk."""
    defaults: dict[str, Any] = {
        "output_dir": get_default_download_dir(),
        "mode": "video_audio",
        "resolution": "1080",
        "video_format": "mp4",
        "video_codec": "auto",
        "audio_format": "auto",
        "audio_quality": "192",
        "theme": "system",
    }
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except (OSError, json.JSONDecodeError):
        pass

    if not Path(defaults["output_dir"]).exists():
        defaults["output_dir"] = get_default_download_dir()
    return defaults


def save_settings(settings: dict[str, Any]) -> None:
    """Persist user settings to disk."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(
            json.dumps(settings, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def normalize_url(url: str) -> str:
    """Normalize and trim a YouTube URL."""
    cleaned = url.strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned
    return cleaned


def is_valid_url(url: str) -> bool:
    """Check whether a URL looks like a valid HTTP(S) URL."""
    cleaned = normalize_url(url)
    return cleaned.startswith(("http://", "https://")) and "." in cleaned


def format_duration(seconds: Optional[float | int]) -> str:
    """Format seconds into HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0:
        return "En vivo / Desconocida"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_bytes(num_bytes: Optional[float | int]) -> str:
    """Format byte count into human-readable string."""
    if num_bytes is None or num_bytes <= 0:
        return "—"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} PB"


def format_views(views: Optional[int]) -> str:
    """Format view count concisely."""
    if views is None or views < 0:
        return "—"
    if views >= 1_000_000:
        return f"{views / 1_000_000:.1f} M vistas"
    if views >= 1_000:
        return f"{views / 1_000:.1f} K vistas"
    return f"{views} vistas"


def get_compatible_audio_formats(video_format: str) -> set[str]:
    """Return audio formats compatible with the given video container."""
    return CONTAINER_AUDIO_SUPPORT.get(video_format, {"auto", "aac", "mp3"})


def _codec_filter(video_codec: str) -> str:
    """Return yt-dlp format filter expression for the chosen video codec."""
    mapping = {
        "avc1": "[vcodec^=avc1]",
        "hevc": "[vcodec~='^(hev1|hvc1|hevc)']",
        "vp9": "[vcodec~='^(vp9|vp09)']",
        "av01": "[vcodec^=av01]",
    }
    return mapping.get(video_codec, "")


def _audio_stream_selector(audio_format: str, video_format: str) -> str:
    """Return preferred bestaudio selector for the chosen container/audio format."""
    if audio_format == "auto":
        if video_format == "webm":
            return "bestaudio[acodec~='^(opus|vorbis)']/bestaudio"
        return "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio"

    pref_map = {
        "aac": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
        "opus": "bestaudio[acodec^=opus]/bestaudio",
        "vorbis": "bestaudio[acodec^=vorbis]/bestaudio",
    }
    return pref_map.get(audio_format, "bestaudio")


def build_ydl_options(
    config: DownloadConfig,
    progress_hook: Optional[Callable[[dict[str, Any]], None]] = None,
    logger: Optional[Any] = None,
) -> dict[str, Any]:
    """Build yt-dlp options dictionary from DownloadConfig."""
    outtmpl = os.path.join(config.output_dir, "%(title)s.%(ext)s")
    if config.allow_playlist:
        outtmpl = os.path.join(config.output_dir, "%(playlist_title)s", "%(playlist_index)s - %(title)s.%(ext)s")

    opts: dict[str, Any] = {
        "outtmpl": outtmpl,
        "noplaylist": not config.allow_playlist,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": False,
        "noprogress": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
    }

    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]
    if logger is not None:
        opts["logger"] = logger

    if config.mode == "audio_only":
        opts["format"] = "bestaudio/best"
        if config.audio_format != "auto":
            codec_map = {
                "aac": "m4a",
                "mp3": "mp3",
                "opus": "opus",
                "flac": "flac",
                "wav": "wav",
                "vorbis": "vorbis",
            }
            target_codec = codec_map.get(config.audio_format, "mp3")
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": target_codec,
                    "preferredquality": config.audio_quality,
                }
            ]
        return opts

    res_filter = "" if config.resolution == "best" else f"[height<={config.resolution}]"
    c_filter = _codec_filter(config.video_codec)

    if config.mode == "video_only":
        parts = []
        if c_filter:
            parts.append(f"bestvideo{res_filter}{c_filter}")
        parts.append(f"bestvideo{res_filter}")
        parts.append("bestvideo")
        opts["format"] = "/".join(dict.fromkeys(parts))
        opts["postprocessors"] = [
            {
                "key": "FFmpegVideoRemuxer",
                "preferedformat": config.video_format,
            }
        ]
        return opts

    # Mode: video_audio
    audio_sel = _audio_stream_selector(config.audio_format, config.video_format)
    format_candidates: list[str] = []
    if c_filter:
        format_candidates.append(f"bestvideo{res_filter}{c_filter}+{audio_sel}")
    format_candidates.append(f"bestvideo{res_filter}+{audio_sel}")
    if res_filter:
        format_candidates.append(f"best{res_filter}")
    format_candidates.append("best")
    opts["format"] = "/".join(dict.fromkeys(format_candidates))
    opts["merge_output_format"] = config.video_format

    # If user explicitly picked an audio format supported by the container,
    # transcode the audio track during merge while copying video losslessly.
    if (
        config.audio_format != "auto"
        and config.audio_format in get_compatible_audio_formats(config.video_format)
        and config.audio_format in AUDIO_CODEC_LIBS
    ):
        lib, uses_bitrate = AUDIO_CODEC_LIBS[config.audio_format]
        merger_args = ["-c:v", "copy", "-c:a", lib]
        if uses_bitrate and config.audio_quality != "0":
            merger_args.extend(["-b:a", f"{config.audio_quality}k"])
        opts["postprocessor_args"] = {"merger": merger_args}

    return opts


class _YdlLogger:
    """Forward yt-dlp messages to a callback."""

    def __init__(self, emit_fn: Callable[[str], None]) -> None:
        self._emit = emit_fn

    def debug(self, msg: str) -> None:
        if msg.startswith("[Merger]") or msg.startswith("[ExtractAudio]") or msg.startswith("[VideoRemuxer]"):
            self._emit(msg)

    def info(self, msg: str) -> None:
        self._emit(msg)

    def warning(self, msg: str) -> None:
        self._emit(f"Aviso: {msg}")

    def error(self, msg: str) -> None:
        self._emit(f"Error: {msg}")


class VideoAnalyzerWorker(QThread):
    """Background worker that extracts video metadata and thumbnail."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, url: str, allow_playlist: bool = False) -> None:
        super().__init__()
        self.url = normalize_url(url)
        self.allow_playlist = allow_playlist

    def run(self) -> None:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": not self.allow_playlist,
            "extract_flat": "in_playlist" if self.allow_playlist else False,
            "skip_download": True,
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.url, download=False)
                if not info:
                    self.failed.emit("No se pudo obtener información del enlace.")
                    return

            is_playlist = info.get("_type") == "playlist"
            entries = info.get("entries") or []
            playlist_count = len(entries) if is_playlist else 0

            meta = entries[0] if (is_playlist and entries) else info
            title = info.get("title") or meta.get("title") or "Sin título"
            channel = meta.get("uploader") or meta.get("channel") or info.get("uploader") or "Canal desconocido"
            duration = meta.get("duration")
            views = meta.get("view_count")
            thumb_url = meta.get("thumbnail") or info.get("thumbnail")

            resolutions: set[int] = set()
            codecs: set[str] = set()
            for fmt in meta.get("formats") or []:
                height = fmt.get("height")
                vcodec = fmt.get("vcodec") or ""
                if height and vcodec and vcodec != "none":
                    resolutions.add(int(height))
                if vcodec and vcodec != "none":
                    if vcodec.startswith("avc1"):
                        codecs.add("H.264")
                    elif vcodec.startswith(("hev1", "hvc1", "hevc")):
                        codecs.add("H.265")
                    elif vcodec.startswith(("vp9", "vp09")):
                        codecs.add("VP9")
                    elif vcodec.startswith("av01"):
                        codecs.add("AV1")

            thumb_bytes = b""
            if thumb_url:
                try:
                    req = urllib.request.Request(
                        thumb_url,
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        thumb_bytes = resp.read()
                except Exception:
                    thumb_bytes = b""

            video_info = VideoInfo(
                title=title,
                channel=channel,
                duration_str=format_duration(duration),
                view_count_str=format_views(views),
                thumbnail_bytes=thumb_bytes,
                available_resolutions=sorted(resolutions, reverse=True),
                available_codecs=sorted(codecs),
                is_playlist=is_playlist,
                playlist_count=playlist_count,
            )
            self.finished_ok.emit(video_info)
        except yt_dlp.utils.DownloadError as exc:
            self.failed.emit(f"No se pudo analizar el vídeo: {exc}")
        except Exception as exc:
            self.failed.emit(f"Error inesperado al analizar: {exc}")


class DownloadWorker(QThread):
    """Background worker that downloads and processes media using yt-dlp."""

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
        """Request cancellation of the active download."""
        self._cancel_event.set()

    def _progress_hook(self, data: dict[str, Any]) -> None:
        if self._cancel_event.is_set():
            raise DownloadCancelledError("Descarga cancelada por el usuario.")

        status = data.get("status")
        if status == "downloading":
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            percent = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = data.get("speed")
            eta = data.get("eta")

            size_str = f"{format_bytes(downloaded)} / {format_bytes(total)}" if total > 0 else format_bytes(downloaded)
            speed_str = f"{format_bytes(speed)}/s" if speed else "—"
            eta_str = format_duration(eta) if eta is not None else "—"
            self.progress_changed.emit(min(percent, 100.0), size_str, speed_str, eta_str)
            self.status_changed.emit("Descargando...")
        elif status == "finished":
            self.progress_changed.emit(100.0, "Completado", "—", "00:00")
            self.status_changed.emit("Procesando con FFmpeg...")
            self.log_message.emit("Descarga de flujo completada. Procesando archivo final...")

    def run(self) -> None:
        try:
            Path(self.config.output_dir).mkdir(parents=True, exist_ok=True)
            logger = _YdlLogger(self.log_message.emit)
            opts = build_ydl_options(
                self.config,
                progress_hook=self._progress_hook,
                logger=logger,
            )
            self.status_changed.emit("Iniciando descarga...")
            self.log_message.emit(f"Iniciando descarga desde: {self.config.url}")

            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([normalize_url(self.config.url)])

            if self._cancel_event.is_set():
                self.failed.emit("Descarga cancelada por el usuario.")
                return

            self.status_changed.emit("¡Descarga completada!")
            self.finished_ok.emit(self.config.output_dir)
        except DownloadCancelledError:
            self.status_changed.emit("Cancelado")
            self.failed.emit("Descarga cancelada por el usuario.")
        except yt_dlp.utils.DownloadError as exc:
            msg = str(exc)
            if "Descarga cancelada" in msg:
                self.status_changed.emit("Cancelado")
                self.failed.emit("Descarga cancelada por el usuario.")
            else:
                self.status_changed.emit("Error en la descarga")
                self.failed.emit(f"Error de yt-dlp: {msg}")
        except Exception as exc:
            self.status_changed.emit("Error inesperado")
            self.failed.emit(f"Error inesperado: {exc}")
