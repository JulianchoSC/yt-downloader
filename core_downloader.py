"""Platform-independent core backend for YouTube analysis, downloading, and FFmpeg post-processing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp
from yt_dlp.postprocessor import PostProcessor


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

EXPORT_PROFILES = ("standard", "davinci_resolve")

DAVINCI_FPS_OPTIONS = (
    "auto",
    "23.976",
    "24",
    "25",
    "29.97",
    "30",
    "50",
    "59.94",
    "60",
)

STANDARD_CFR_RATES = (
    ("23.976", 24000.0 / 1001.0),
    ("24", 24.0),
    ("25", 25.0),
    ("29.97", 30000.0 / 1001.0),
    ("30", 30.0),
    ("48", 48.0),
    ("50", 50.0),
    ("59.94", 60000.0 / 1001.0),
    ("60", 60.0),
    ("120", 120.0),
)

FPS_RATIONAL_MAP = {
    "23.976": "24000/1001",
    "24": "24",
    "25": "25",
    "29.97": "30000/1001",
    "30": "30",
    "48": "48",
    "50": "50",
    "59.94": "60000/1001",
    "60": "60",
    "120": "120",
}

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ts"}
AUDIO_EXTENSIONS = {".m4a", ".mp3", ".opus", ".ogg", ".flac", ".wav", ".aac", ".weba"}


class DownloadCancelledError(Exception):
    """Raised when the user cancels an active download or conversion."""


@dataclass
class DownloadConfig:
    """User-selected configuration for a download."""

    url: str
    output_dir: str
    mode: str = "video_audio"       # "video_audio", "audio_only", "video_only"
    resolution: str = "best"        # "best", "2160", "1440", "1080", "720", "480", "360", "240", "144"
    video_format: str = "mp4"       # "mp4", "mkv", "webm", "mov"
    video_codec: str = "auto"       # "auto", "avc1", "hevc", "vp9", "av01"
    audio_format: str = "auto"      # "auto", "aac", "mp3", "opus", "flac", "wav", "vorbis"
    audio_quality: str = "192"      # "0" (best), "320", "256", "192", "128"
    allow_playlist: bool = False
    export_profile: str = "standard"  # "standard", "davinci_resolve"
    davinci_fps: str = "auto"         # "auto", "23.976", "24", "25", "29.97", "30", "50", "59.94", "60"
    auto_fix_vfr: bool = True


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
    available_fps: list[int] = field(default_factory=list)
    available_audio_formats: list[str] = field(default_factory=list)
    duration_seconds: Optional[float] = None


@dataclass
class MediaProbeInfo:
    """Media stream and frame-rate metadata probed via FFprobe."""

    file_path: str
    video_codec: str = ""
    pix_fmt: str = ""
    width: int = 0
    height: int = 0
    audio_codec: str = ""
    audio_channels: int = 0
    audio_sample_rate: int = 0
    r_frame_rate: str = ""
    avg_frame_rate: str = ""
    r_fps: float = 0.0
    avg_fps: float = 0.0
    detected_fps: float = 30.0
    duration: float = 0.0
    is_vfr: bool = False
    vfr_reason: str = ""


@dataclass
class DownloadedFileItem:
    """Metadata for a downloaded media file on disk."""

    name: str
    path: str
    size_bytes: int
    modified_ts: float
    extension: str
    media_type: str  # "video", "audio", "other"


def has_ffmpeg() -> bool:
    """Return True if ffmpeg binary is available on PATH."""
    return shutil.which("ffmpeg") is not None


def has_ffprobe() -> bool:
    """Return True if ffprobe binary is available on PATH."""
    return shutil.which("ffprobe") is not None


def get_default_download_dir() -> str:
    """Return the default download directory for the current user."""
    for candidate in (Path.home() / "Descargas", Path.home() / "Downloads", Path.home()):
        if candidate.exists() and candidate.is_dir():
            return str(candidate)
    return str(Path.home())


def load_settings(settings_file: Optional[Path] = None, default_dir: Optional[str] = None) -> dict[str, Any]:
    """Load persisted user settings from disk."""
    target_file = settings_file or SETTINGS_FILE
    fallback_dir = default_dir or get_default_download_dir()
    defaults: dict[str, Any] = {
        "output_dir": fallback_dir,
        "mode": "video_audio",
        "resolution": "1080",
        "video_format": "mp4",
        "video_codec": "auto",
        "audio_format": "auto",
        "audio_quality": "192",
        "theme": "system",
        "export_profile": "standard",
        "davinci_fps": "auto",
        "auto_fix_vfr": True,
    }
    try:
        if target_file.exists():
            data = json.loads(target_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except (OSError, json.JSONDecodeError):
        pass

    if not Path(defaults["output_dir"]).exists():
        defaults["output_dir"] = fallback_dir
    return defaults


def save_settings(settings: dict[str, Any], settings_file: Optional[Path] = None) -> None:
    """Persist user settings to disk."""
    target_file = settings_file or SETTINGS_FILE
    try:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text(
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


def list_downloaded_files(directory: str) -> list[DownloadedFileItem]:
    """Return media files stored in directory sorted by most recent first."""
    base = Path(directory)
    if not base.exists() or not base.is_dir():
        return []

    items: list[DownloadedFileItem] = []
    try:
        for entry in base.iterdir():
            if not entry.is_file() or entry.name.startswith("."):
                continue
            ext = entry.suffix.lower()
            if ext in (".part", ".ytdl", ".tmp", ".temp"):
                continue
            if ext in VIDEO_EXTENSIONS:
                media_type = "video"
            elif ext in AUDIO_EXTENSIONS:
                media_type = "audio"
            else:
                media_type = "other"
            try:
                st = entry.stat()
            except OSError:
                continue
            items.append(
                DownloadedFileItem(
                    name=entry.name,
                    path=str(entry),
                    size_bytes=st.st_size,
                    modified_ts=st.st_mtime,
                    extension=ext.lstrip("."),
                    media_type=media_type,
                )
            )
    except OSError:
        return []

    items.sort(key=lambda item: item.modified_ts, reverse=True)
    return items


def parse_frame_rate(rate_str: Optional[str]) -> float:
    """Parse an FFprobe fractional frame rate string such as '30000/1001' into float."""
    if not rate_str:
        return 0.0
    text = str(rate_str).strip()
    if "/" in text:
        num_s, den_s = text.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            if den <= 0:
                return 0.0
            return num / den
        except ValueError:
            return 0.0
    try:
        val = float(text)
        return val if val > 0 else 0.0
    except ValueError:
        return 0.0


def snap_to_standard_fps(fps: float) -> str:
    """Snap a measured frame rate to the closest standard CFR string."""
    if fps <= 0:
        return "30"
    clamped = max(1.0, min(fps, 120.0))
    closest_label, closest_val = min(STANDARD_CFR_RATES, key=lambda item: abs(clamped - item[1]))
    if abs(clamped - closest_val) / closest_val <= 0.015:
        return closest_label
    if abs(clamped - round(clamped)) < 0.05:
        return str(int(round(clamped)))
    return f"{clamped:.3f}".rstrip("0").rstrip(".")


def fps_to_ffmpeg_expr(fps_value: str | float) -> str:
    """Convert an FPS label or number into an exact FFmpeg rational/numeric expression."""
    if isinstance(fps_value, (int, float)):
        key = snap_to_standard_fps(float(fps_value))
        return FPS_RATIONAL_MAP.get(key, key)
    cleaned = str(fps_value).strip()
    if cleaned in FPS_RATIONAL_MAP:
        return FPS_RATIONAL_MAP[cleaned]
    try:
        parsed = float(cleaned)
        if parsed > 0:
            key = snap_to_standard_fps(parsed)
            return FPS_RATIONAL_MAP.get(key, cleaned)
    except ValueError:
        pass
    return "30"


def probe_video_media(file_path: str, sample_seconds: int = 20) -> Optional[MediaProbeInfo]:
    """Inspect a media file using FFprobe to detect codec, pixel format, audio, and VFR."""
    if not has_ffprobe() or not os.path.isfile(file_path):
        return None

    try:
        stream_out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,channels,sample_rate",
                "-of",
                "json",
                file_path,
            ],
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        meta = json.loads(stream_out)
    except Exception:
        return None

    streams = meta.get("streams") or []
    fmt_info = meta.get("format") or {}
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = 0.0
    try:
        duration = float(fmt_info.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0

    info = MediaProbeInfo(file_path=file_path, duration=duration)
    if audio_stream:
        info.audio_codec = str(audio_stream.get("codec_name") or "").lower()
        try:
            info.audio_channels = int(audio_stream.get("channels") or 0)
        except (TypeError, ValueError):
            info.audio_channels = 0
        try:
            info.audio_sample_rate = int(audio_stream.get("sample_rate") or 0)
        except (TypeError, ValueError):
            info.audio_sample_rate = 0

    if not video_stream:
        return info

    info.video_codec = str(video_stream.get("codec_name") or "").lower()
    info.pix_fmt = str(video_stream.get("pix_fmt") or "").lower()
    info.width = int(video_stream.get("width") or 0)
    info.height = int(video_stream.get("height") or 0)
    info.r_frame_rate = str(video_stream.get("r_frame_rate") or "")
    info.avg_frame_rate = str(video_stream.get("avg_frame_rate") or "")
    info.r_fps = parse_frame_rate(info.r_frame_rate)
    info.avg_fps = parse_frame_rate(info.avg_frame_rate)

    # Packet-level timing check over the first sample_seconds to catch container-masked VFR.
    packet_durations: list[float] = []
    try:
        pkt_out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-read_intervals",
                f"%+{max(5, int(sample_seconds))}",
                "-show_entries",
                "packet=pts_time,duration_time",
                "-of",
                "json",
                file_path,
            ],
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
        )
        packets = json.loads(pkt_out).get("packets") or []
        raw_durs = [
            float(p["duration_time"])
            for p in packets
            if p.get("duration_time") is not None and float(p["duration_time"]) > 0
        ]
        if len(raw_durs) >= 10:
            packet_durations = raw_durs[:-1]
        else:
            pts_vals = sorted(
                float(p["pts_time"])
                for p in packets
                if p.get("pts_time") is not None
            )
            deltas = [
                pts_vals[i + 1] - pts_vals[i]
                for i in range(len(pts_vals) - 1)
                if (pts_vals[i + 1] - pts_vals[i]) > 1e-5
            ]
            if len(deltas) >= 10:
                packet_durations = deltas[:-1]
    except Exception:
        packet_durations = []

    median_fps = 0.0
    vfr_reasons: list[str] = []

    if info.r_fps > 240.0:
        vfr_reasons.append(f"r_frame_rate anómalo ({info.r_frame_rate})")
    elif info.r_fps > 0 and info.avg_fps > 0:
        diff_ratio = abs(info.r_fps - info.avg_fps) / max(info.r_fps, info.avg_fps)
        if diff_ratio > 0.015:
            vfr_reasons.append(f"r_frame_rate ({info.r_fps:.3f}) != avg_frame_rate ({info.avg_fps:.3f})")

    if len(packet_durations) >= 10:
        sorted_durs = sorted(packet_durations)
        median_dur = sorted_durs[len(sorted_durs) // 2]
        if median_dur > 0:
            median_fps = 1.0 / median_dur
            outliers = sum(1 for d in packet_durations if abs(d - median_dur) / median_dur > 0.08)
            if outliers >= 3 and (outliers / len(packet_durations)) > 0.02:
                vfr_reasons.append(
                    f"intervalos variables ({outliers}/{len(packet_durations)} fotogramas fuera de tolerancia)"
                )

    if vfr_reasons:
        info.is_vfr = True
        info.vfr_reason = "; ".join(vfr_reasons)

    if 1.0 <= info.avg_fps <= 120.0:
        info.detected_fps = info.avg_fps
    elif 1.0 <= median_fps <= 120.0:
        info.detected_fps = median_fps
    elif 1.0 <= info.r_fps <= 120.0:
        info.detected_fps = info.r_fps
    else:
        info.detected_fps = 30.0

    return info


def resolve_target_fps(config: DownloadConfig, probe: Optional[MediaProbeInfo]) -> str:
    """Resolve the target CFR value string for DaVinci or VFR->CFR conversion."""
    if config.export_profile == "davinci_resolve" and config.davinci_fps != "auto":
        return config.davinci_fps
    if probe is not None and probe.detected_fps > 0:
        return snap_to_standard_fps(probe.detected_fps)
    return "30"


def needs_davinci_transcode(probe: MediaProbeInfo, config: DownloadConfig) -> tuple[bool, list[str]]:
    """Determine whether a downloaded file needs FFmpeg transcoding for DaVinci Resolve."""
    reasons: list[str] = []
    ext = Path(probe.file_path).suffix.lower()
    if ext != ".mp4":
        reasons.append(f"contenedor {ext or 'desconocido'} -> MP4")
    if probe.video_codec != "h264":
        reasons.append(f"códec de vídeo {probe.video_codec or 'desconocido'} -> H.264")
    if probe.pix_fmt != "yuv420p":
        reasons.append(f"formato de píxel {probe.pix_fmt or 'desconocido'} -> yuv420p")
    if probe.is_vfr:
        reasons.append(f"VFR detectado ({probe.vfr_reason}) -> CFR")

    if config.davinci_fps != "auto":
        try:
            target = float(config.davinci_fps)
            if abs(probe.detected_fps - target) > 0.05:
                reasons.append(f"FPS {probe.detected_fps:.2f} -> {config.davinci_fps} CFR")
        except ValueError:
            pass

    if config.mode == "video_audio" and probe.audio_codec and probe.audio_codec != "aac":
        reasons.append(f"códec de audio {probe.audio_codec} -> AAC")

    return bool(reasons), reasons


def build_ffmpeg_davinci_command(
    input_path: str,
    output_path: str,
    target_fps: str,
    include_audio: bool = True,
    audio_quality: str = "192",
    width: int = 0,
    height: int = 0,
) -> list[str]:
    """Build FFmpeg argv for DaVinci Resolve Compatible profile (H.264, yuv420p, AAC, CFR)."""
    fps_expr = fps_to_ffmpeg_expr(target_fps)
    vf_parts = [f"fps={fps_expr}"]
    if (width and width % 2 != 0) or (height and height % 2 != 0):
        vf_parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostats",
        "-progress",
        "pipe:1",
        "-i",
        input_path,
        "-map",
        "0:v:0",
    ]
    if include_audio:
        cmd.extend(["-map", "0:a:0?"])

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-vf",
            ",".join(vf_parts),
            "-fps_mode",
            "cfr",
        ]
    )

    if include_audio:
        bitrate = "256" if audio_quality == "0" else (audio_quality or "192")
        cmd.extend(["-c:a", "aac", "-b:a", f"{bitrate}k", "-ar", "48000"])
    else:
        cmd.append("-an")

    cmd.extend(["-movflags", "+faststart", output_path])
    return cmd


def build_ffmpeg_cfr_command(
    input_path: str,
    output_path: str,
    target_fps: str,
    include_audio: bool = True,
    width: int = 0,
    height: int = 0,
) -> list[str]:
    """Build FFmpeg argv to convert a VFR video stream to CFR while keeping original container/audio."""
    ext = Path(output_path).suffix.lower()
    fps_expr = fps_to_ffmpeg_expr(target_fps)
    vf_parts = [f"fps={fps_expr}"]
    if (width and width % 2 != 0) or (height and height % 2 != 0):
        vf_parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-nostats",
        "-progress",
        "pipe:1",
        "-i",
        input_path,
        "-map",
        "0:v:0",
    ]
    if include_audio:
        cmd.extend(["-map", "0:a:0?"])

    if ext == ".webm":
        cmd.extend(["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-pix_fmt", "yuv420p"])
    else:
        cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"])

    cmd.extend(["-vf", ",".join(vf_parts), "-fps_mode", "cfr"])

    if include_audio:
        cmd.extend(["-c:a", "copy"])
    else:
        cmd.append("-an")

    if ext in (".mp4", ".mov"):
        cmd.extend(["-movflags", "+faststart"])

    cmd.append(output_path)
    return cmd


def run_ffmpeg_command(
    cmd: list[str],
    total_duration: float = 0.0,
    progress_cb: Optional[Callable[[float, str, str, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """Execute an FFmpeg command with live progress reporting and cancellation support."""
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    stderr_lines: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_lines.append(line)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise DownloadCancelledError("Conversión FFmpeg cancelada por el usuario.")

            text = line.strip()
            if text.startswith("out_time_us=") and total_duration > 0 and progress_cb is not None:
                try:
                    out_us = int(text.split("=", 1)[1])
                    pct = max(0.0, min(99.5, (out_us / 1_000_000.0) / total_duration * 100.0))
                    progress_cb(pct, "Convirtiendo con FFmpeg...", "—", "—")
                except ValueError:
                    pass
            elif text == "progress=end" and progress_cb is not None:
                progress_cb(100.0, "Conversión completada", "—", "00:00")

        retcode = proc.wait()
        stderr_thread.join(timeout=2)
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Conversión FFmpeg cancelada por el usuario.")
        if retcode != 0:
            tail = "".join(stderr_lines[-12:]).strip()
            raise RuntimeError(f"FFmpeg falló (código {retcode}): {tail}")
    finally:
        if proc.poll() is None:
            proc.kill()
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()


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
    ffmpeg_available: Optional[bool] = None,
) -> dict[str, Any]:
    """Build yt-dlp options dictionary from DownloadConfig."""
    use_ffmpeg = has_ffmpeg() if ffmpeg_available is None else ffmpeg_available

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
        if not use_ffmpeg:
            if config.audio_format in ("opus", "vorbis"):
                opts["format"] = (
                    "bestaudio[ext=webm][protocol=https]/bestaudio[ext=webm]/"
                    "bestaudio[ext=m4a][protocol=https]/bestaudio/best"
                )
            else:
                opts["format"] = (
                    "bestaudio[ext=m4a][protocol=https]/bestaudio[acodec^=mp4a][protocol=https]/"
                    "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best"
                )
            return opts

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

    # DaVinci Resolve profile: prefer H.264 + M4A into MP4 so postprocessing is fast or zero-loss when already compliant
    if config.export_profile == "davinci_resolve":
        if config.mode == "video_only":
            parts = [
                f"bestvideo{res_filter}[vcodec^=avc1]",
                f"bestvideo{res_filter}",
                "bestvideo",
            ]
            opts["format"] = "/".join(dict.fromkeys(parts))
            if use_ffmpeg:
                opts["postprocessors"] = [
                    {
                        "key": "FFmpegVideoRemuxer",
                        "preferedformat": "mp4",
                    }
                ]
            return opts

        if not use_ffmpeg:
            parts = [
                f"best{res_filter}[ext=mp4][vcodec!=none][acodec!=none]",
                f"best{res_filter}[vcodec!=none][acodec!=none]",
                "best[vcodec!=none][acodec!=none]",
                "best",
            ]
            opts["format"] = "/".join(dict.fromkeys(parts))
            return opts

        audio_sel = "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio"
        candidates = [
            f"bestvideo{res_filter}[vcodec^=avc1]+{audio_sel}",
            f"bestvideo{res_filter}+{audio_sel}",
        ]
        if res_filter:
            candidates.append(f"best{res_filter}")
        candidates.append("best")
        opts["format"] = "/".join(dict.fromkeys(candidates))
        opts["merge_output_format"] = "mp4"
        return opts

    # Standard mode
    c_filter = _codec_filter(config.video_codec)

    if config.mode == "video_only":
        parts = []
        if not use_ffmpeg:
            if c_filter:
                parts.append(f"bestvideo{res_filter}{c_filter}[ext=mp4][protocol=https]")
            parts.append(f"bestvideo{res_filter}[ext=mp4][protocol=https]")
        if c_filter:
            parts.append(f"bestvideo{res_filter}{c_filter}")
        parts.append(f"bestvideo{res_filter}")
        parts.append("bestvideo")
        opts["format"] = "/".join(dict.fromkeys(parts))
        if use_ffmpeg:
            opts["postprocessors"] = [
                {
                    "key": "FFmpegVideoRemuxer",
                    "preferedformat": config.video_format,
                }
            ]
        return opts

    if not use_ffmpeg:
        parts = [
            f"best{res_filter}[ext=mp4][vcodec!=none][acodec!=none]",
            f"best{res_filter}[vcodec!=none][acodec!=none]",
            "best[vcodec!=none][acodec!=none]",
            "best",
        ]
        opts["format"] = "/".join(dict.fromkeys(parts))
        return opts

    # Mode: video_audio with FFmpeg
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
        if msg.startswith(("[Merger]", "[ExtractAudio]", "[VideoRemuxer]")):
            self._emit(msg)

    def info(self, msg: str) -> None:
        self._emit(msg)

    def warning(self, msg: str) -> None:
        self._emit(f"Aviso: {msg}")

    def error(self, msg: str) -> None:
        self._emit(f"Error: {msg}")


class MediaCompatibilityPostProcessor(PostProcessor):
    """yt-dlp postprocessor that probes downloaded videos with FFprobe and fixes VFR or applies DaVinci profile."""

    def __init__(
        self,
        config: DownloadConfig,
        progress_cb: Optional[Callable[[float, str, str, str], None]] = None,
        status_cb: Optional[Callable[[str], None]] = None,
        log_cb: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.progress_cb = progress_cb
        self.status_cb = status_cb
        self.log_cb = log_cb
        self.cancel_event = cancel_event
        self.processed_files: list[str] = []

    def _log(self, msg: str) -> None:
        if self.log_cb is not None:
            self.log_cb(msg)

    def _status(self, msg: str) -> None:
        if self.status_cb is not None:
            self.status_cb(msg)

    def run(self, information: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
        filepath = information.get("filepath") or information.get("_filename")
        if not filepath or not os.path.isfile(filepath):
            return [], information

        if self.cancel_event is not None and self.cancel_event.is_set():
            raise DownloadCancelledError("Descarga cancelada por el usuario.")

        if self.config.mode == "audio_only":
            self.processed_files.append(filepath)
            return [], information

        if not (has_ffprobe() and has_ffmpeg()):
            self.processed_files.append(filepath)
            return [], information

        self._status("Analizando archivo con FFprobe...")
        probe = probe_video_media(filepath)
        if probe is None or not probe.video_codec:
            self.processed_files.append(filepath)
            return [], information

        fps_summary = f"{probe.detected_fps:.2f} fps ({'VFR' if probe.is_vfr else 'CFR'})"
        self._log(
            f"[FFprobe] {Path(filepath).name}: vídeo={probe.video_codec} ({probe.pix_fmt}), "
            f"audio={probe.audio_codec or 'ninguno'}, tasa={fps_summary}"
        )
        if probe.is_vfr and probe.vfr_reason:
            self._log(f"[FFprobe] Motivo VFR: {probe.vfr_reason}")

        include_audio = self.config.mode == "video_audio"
        target_fps = resolve_target_fps(self.config, probe)

        if self.config.export_profile == "davinci_resolve":
            should_transcode, reasons = needs_davinci_transcode(probe, self.config)
            if not should_transcode:
                self._log("[DaVinci Resolve] El archivo ya cumple H.264 / yuv420p / AAC / CFR. Sin recodificación.")
                self.processed_files.append(filepath)
                return [], information

            self._log(f"[DaVinci Resolve] Convirtiendo a {target_fps} fps CFR ({', '.join(reasons)})...")
            self._status(f"Convirtiendo para DaVinci Resolve ({target_fps} fps CFR)...")
            final_path = str(Path(filepath).with_suffix(".mp4"))
            tmp_path = str(Path(final_path).with_name(f".{Path(final_path).stem}.davinci_tmp.mp4"))
            cmd = build_ffmpeg_davinci_command(
                input_path=filepath,
                output_path=tmp_path,
                target_fps=target_fps,
                include_audio=include_audio,
                audio_quality=self.config.audio_quality,
                width=probe.width,
                height=probe.height,
            )
            try:
                run_ffmpeg_command(cmd, total_duration=probe.duration, progress_cb=self.progress_cb, cancel_event=self.cancel_event)
                if os.path.abspath(filepath) != os.path.abspath(final_path) and os.path.exists(filepath):
                    os.remove(filepath)
                os.replace(tmp_path, final_path)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise

            information["filepath"] = final_path
            information["ext"] = "mp4"
            self._log(f"[DaVinci Resolve] Archivo listo: {Path(final_path).name}")
            self.processed_files.append(final_path)
            return [], information

        # Standard profile: convert VFR -> CFR automatically only when FFprobe detects VFR
        if self.config.auto_fix_vfr and probe.is_vfr:
            self._log(f"[FFmpeg CFR] VFR detectado -> convirtiendo a {target_fps} fps CFR...")
            self._status(f"Corrigiendo VFR a {target_fps} fps CFR...")
            ext = Path(filepath).suffix or ".mp4"
            tmp_path = str(Path(filepath).with_name(f".{Path(filepath).stem}.cfr_tmp{ext}"))
            cmd = build_ffmpeg_cfr_command(
                input_path=filepath,
                output_path=tmp_path,
                target_fps=target_fps,
                include_audio=include_audio,
                width=probe.width,
                height=probe.height,
            )
            try:
                run_ffmpeg_command(cmd, total_duration=probe.duration, progress_cb=self.progress_cb, cancel_event=self.cancel_event)
                os.replace(tmp_path, filepath)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise
            self._log(f"[FFmpeg CFR] Conversión VFR->CFR completada: {Path(filepath).name}")

        self.processed_files.append(filepath)
        return [], information


def analyze_video_url(
    url: str,
    allow_playlist: bool = False,
    fetch_thumbnail: bool = True,
) -> VideoInfo:
    """Extract metadata, available resolutions, codecs, FPS, and optional thumbnail from a YouTube URL."""
    cleaned_url = normalize_url(url)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": not allow_playlist,
        "extract_flat": "in_playlist" if allow_playlist else False,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(cleaned_url, download=False)
        if not info:
            raise RuntimeError("No se pudo obtener información del enlace.")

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
    fps_set: set[int] = set()
    audio_formats: set[str] = set()

    for fmt in meta.get("formats") or []:
        height = fmt.get("height")
        vcodec = fmt.get("vcodec") or ""
        acodec = fmt.get("acodec") or ""
        fps_val = fmt.get("fps")

        if height and vcodec and vcodec != "none":
            resolutions.add(int(height))
        if fps_val and vcodec and vcodec != "none":
            try:
                fps_int = int(round(float(fps_val)))
                if 1 <= fps_int <= 240:
                    fps_set.add(fps_int)
            except (TypeError, ValueError):
                pass
        if vcodec and vcodec != "none":
            if vcodec.startswith("avc1"):
                codecs.add("H.264")
            elif vcodec.startswith(("hev1", "hvc1", "hevc")):
                codecs.add("H.265")
            elif vcodec.startswith(("vp9", "vp09")):
                codecs.add("VP9")
            elif vcodec.startswith("av01"):
                codecs.add("AV1")
        if acodec and acodec != "none":
            if acodec.startswith("mp4a"):
                audio_formats.add("AAC (M4A)")
            elif acodec.startswith("opus"):
                audio_formats.add("OPUS")
            elif acodec.startswith("vorbis"):
                audio_formats.add("VORBIS")

    thumb_bytes = b""
    if fetch_thumbnail and thumb_url:
        try:
            req = urllib.request.Request(
                thumb_url,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                thumb_bytes = resp.read()
        except Exception:
            thumb_bytes = b""

    return VideoInfo(
        title=title,
        channel=channel,
        duration_str=format_duration(duration),
        view_count_str=format_views(views),
        thumbnail_bytes=thumb_bytes,
        available_resolutions=sorted(resolutions, reverse=True),
        available_codecs=sorted(codecs),
        is_playlist=is_playlist,
        playlist_count=playlist_count,
        available_fps=sorted(fps_set, reverse=True),
        available_audio_formats=sorted(audio_formats),
        duration_seconds=float(duration) if duration is not None else None,
    )


def _sanitize_filename(name: str) -> str:
    """Sanitize a media title into a safe cross-platform filename stem."""
    invalid = '<>:"/\\|?*\n\r\t'
    cleaned = "".join("_" if ch in invalid else ch for ch in name).strip(" .")
    return cleaned[:120] or "youtube_video"


def _download_with_android_muxer(
    config: DownloadConfig,
    android_muxer: Callable[[str, str, str, Optional[threading.Event]], None],
    progress_cb: Optional[Callable[[float, str, str, str], None]] = None,
    status_cb: Optional[Callable[[str], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> list[str]:
    """Download MP4 video + M4A audio separately and mux losslessly via Android MediaMuxer."""
    cleaned_url = normalize_url(config.url)
    res_filter = "" if config.resolution == "best" else f"[height<={config.resolution}]"
    logger = _YdlLogger(log_cb) if log_cb is not None else None

    if status_cb:
        status_cb("Obteniendo flujos de vídeo y audio...")

    # Probe title & confirm compatible MP4+M4A streams exist
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True}) as ydl:
        info = ydl.extract_info(cleaned_url, download=False)
        if not info:
            raise RuntimeError("No se pudo obtener información del vídeo.")
        if info.get("_type") == "playlist":
            entries = info.get("entries") or []
            if not entries:
                raise RuntimeError("La lista no contiene vídeos.")
            info = entries[0]
            cleaned_url = info.get("webpage_url") or info.get("url") or cleaned_url

    title = _sanitize_filename(str(info.get("title") or "youtube_video"))
    final_path = os.path.join(config.output_dir, f"{title}.mp4")

    with tempfile.TemporaryDirectory(prefix="ytdl_mux_", dir=config.output_dir) as tmpdir:
        video_tmpl = os.path.join(tmpdir, "video.%(ext)s")
        audio_tmpl = os.path.join(tmpdir, "audio.%(ext)s")

        def make_hook(weight_start: float, weight_span: float, label: str) -> Callable[[dict[str, Any]], None]:
            def _hook(data: dict[str, Any]) -> None:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelledError("Descarga cancelada por el usuario.")
                if data.get("status") == "downloading":
                    dl = data.get("downloaded_bytes") or 0
                    total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                    raw_pct = (dl / total * 100.0) if total > 0 else 0.0
                    overall = min(weight_start + raw_pct * weight_span / 100.0, 99.0)
                    size_str = f"{format_bytes(dl)} / {format_bytes(total)}" if total > 0 else format_bytes(dl)
                    speed = data.get("speed")
                    eta = data.get("eta")
                    speed_str = f"{format_bytes(speed)}/s" if speed else "—"
                    eta_str = format_duration(eta) if eta is not None else "—"
                    if progress_cb:
                        progress_cb(overall, size_str, speed_str, eta_str)
                    if status_cb:
                        status_cb(label)

            return _hook

        # 1. Download direct HTTPS H.264/MP4 video stream (Android MediaMuxer natively supports MP4 + M4A; avoid m3u8/TS)
        video_opts: dict[str, Any] = {
            "outtmpl": video_tmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 5,
            "fragment_retries": 5,
            "format": "/".join(
                dict.fromkeys(
                    [
                        f"bestvideo{res_filter}[ext=mp4][vcodec^=avc1][protocol=https]",
                        f"bestvideo{res_filter}[ext=mp4][vcodec!^=av01][protocol=https]",
                        f"bestvideo{res_filter}[ext=mp4][protocol=https]",
                        "bestvideo[ext=mp4][vcodec^=avc1][protocol=https]",
                        "bestvideo[ext=mp4][protocol=https]",
                        f"bestvideo{res_filter}[ext=mp4][vcodec^=avc1]",
                        f"bestvideo{res_filter}[ext=mp4]",
                    ]
                )
            ),
            "progress_hooks": [make_hook(0.0, 78.0, "Descargando vídeo...")],
        }
        if logger is not None:
            video_opts["logger"] = logger

        with yt_dlp.YoutubeDL(video_opts) as ydl:
            v_info = ydl.extract_info(cleaned_url, download=True)
            v_downloads = (v_info or {}).get("requested_downloads") or []
            video_file = v_downloads[0].get("filepath") if v_downloads else None

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Descarga cancelada por el usuario.")

        # 2. Download direct HTTPS AAC/M4A audio stream
        audio_opts: dict[str, Any] = {
            "outtmpl": audio_tmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 5,
            "fragment_retries": 5,
            "format": (
                "bestaudio[ext=m4a][protocol=https]/"
                "bestaudio[acodec^=mp4a][protocol=https]/"
                "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]"
            ),
            "progress_hooks": [make_hook(78.0, 17.0, "Descargando audio...")],
        }
        if logger is not None:
            audio_opts["logger"] = logger

        with yt_dlp.YoutubeDL(audio_opts) as ydl:
            a_info = ydl.extract_info(cleaned_url, download=True)
            a_downloads = (a_info or {}).get("requested_downloads") or []
            audio_file = a_downloads[0].get("filepath") if a_downloads else None

        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("Descarga cancelada por el usuario.")

        if not video_file or not os.path.isfile(video_file) or not audio_file or not os.path.isfile(audio_file):
            raise RuntimeError("No se encontraron pistas MP4/M4A separadas para combinar.")

        if status_cb:
            status_cb("Combinando vídeo y audio (MediaMuxer)...")
        if progress_cb:
            progress_cb(96.0, "Combinando pistas...", "—", "—")
        if log_cb:
            log_cb("Combinando pistas MP4 + M4A con Android MediaMuxer...")

        android_muxer(video_file, audio_file, final_path, cancel_event)

    if progress_cb:
        progress_cb(100.0, "Completado", "—", "00:00")
    return [final_path]


def _extract_downloaded_filepaths(info: Optional[dict[str, Any]]) -> list[str]:
    """Collect final filepaths from a yt-dlp extract_info result."""
    if not info:
        return []
    paths: list[str] = []
    entries = info.get("entries")
    if entries:
        for entry in entries:
            paths.extend(_extract_downloaded_filepaths(entry))
        return paths

    for dl in info.get("requested_downloads") or []:
        fp = dl.get("filepath")
        if fp and os.path.isfile(fp) and fp not in paths:
            paths.append(fp)

    fp = info.get("filepath") or info.get("_filename")
    if fp and os.path.isfile(fp) and fp not in paths:
        paths.append(fp)
    return paths


def download_video(
    config: DownloadConfig,
    progress_cb: Optional[Callable[[float, str, str, str], None]] = None,
    status_cb: Optional[Callable[[str], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    android_muxer: Optional[Callable[[str, str, str, Optional[threading.Event]], None]] = None,
) -> list[str]:
    """Download media according to DownloadConfig and return list of created file paths."""
    Path(config.output_dir).mkdir(parents=True, exist_ok=True)
    cleaned_url = normalize_url(config.url)

    if status_cb:
        status_cb("Iniciando descarga...")
    if log_cb:
        log_cb(f"Iniciando descarga desde: {cleaned_url}")

    ffmpeg_ok = has_ffmpeg()

    # On Android without FFmpeg, use native Android MediaMuxer for high-res video+audio MP4 downloads
    if not ffmpeg_ok and config.mode == "video_audio" and android_muxer is not None and not config.allow_playlist:
        try:
            files = _download_with_android_muxer(
                config=config,
                android_muxer=android_muxer,
                progress_cb=progress_cb,
                status_cb=status_cb,
                log_cb=log_cb,
                cancel_event=cancel_event,
            )
            if status_cb:
                status_cb("¡Descarga completada!")
            return files
        except DownloadCancelledError:
            raise
        except Exception as exc:
            if log_cb:
                log_cb(f"Aviso MediaMuxer ({exc}); intentando flujo progresivo directo...")

    def _progress_hook(data: dict[str, Any]) -> None:
        if cancel_event is not None and cancel_event.is_set():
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
            if progress_cb:
                progress_cb(min(percent, 100.0), size_str, speed_str, eta_str)
            if status_cb:
                status_cb("Descargando...")
        elif status == "finished":
            if progress_cb:
                progress_cb(100.0, "Completado", "—", "00:00")
            if status_cb:
                status_cb("Procesando archivo..." if ffmpeg_ok else "Finalizando archivo...")
            if log_cb:
                log_cb("Descarga de flujo completada. Procesando archivo final...")

    logger = _YdlLogger(log_cb) if log_cb is not None else None
    opts = build_ydl_options(
        config,
        progress_hook=_progress_hook,
        logger=logger,
        ffmpeg_available=ffmpeg_ok,
    )

    compat_pp: Optional[MediaCompatibilityPostProcessor] = None
    with yt_dlp.YoutubeDL(opts) as ydl:
        if ffmpeg_ok and has_ffprobe() and config.mode != "audio_only":
            if config.export_profile == "davinci_resolve" or config.auto_fix_vfr:
                compat_pp = MediaCompatibilityPostProcessor(
                    config=config,
                    progress_cb=progress_cb,
                    status_cb=status_cb,
                    log_cb=log_cb,
                    cancel_event=cancel_event,
                )
                ydl.add_post_processor(compat_pp, when="post_process")

        info = ydl.extract_info(cleaned_url, download=True)

    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelledError("Descarga cancelada por el usuario.")

    files = list(compat_pp.processed_files) if (compat_pp and compat_pp.processed_files) else _extract_downloaded_filepaths(info)
    if status_cb:
        status_cb("¡Descarga completada!")
    return files
