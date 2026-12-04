"""Android platform integration (permissions, scoped storage, MediaStore, WakeLock, Notifications, MediaMuxer)."""

from __future__ import annotations

import mimetypes
import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from core_downloader import DownloadCancelledError

IS_ANDROID = "ANDROID_ARGUMENT" in os.environ or "ANDROID_PRIVATE" in os.environ


def configure_ssl_certs() -> None:
    """Ensure Python SSL trusts standard CA certificates on Android via certifi."""
    try:
        import certifi

        ca_path = certifi.where()
        if ca_path and os.path.isfile(ca_path):
            os.environ["SSL_CERT_FILE"] = ca_path
            os.environ["REQUESTS_CA_BUNDLE"] = ca_path
    except Exception:
        pass


def _get_android_activity():
    from jnius import autoclass

    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    return PythonActivity.mActivity


def get_sdk_int() -> int:
    """Return Android API level, or 0 on non-Android platforms."""
    if not IS_ANDROID:
        return 0
    try:
        from jnius import autoclass

        Version = autoclass("android.os.Build$VERSION")
        return int(Version.SDK_INT)
    except Exception:
        return 0


def request_android_permissions(callback=None) -> None:
    """Request only missing runtime permissions for the current Android API level."""
    if not IS_ANDROID:
        return
    try:
        from android.permissions import check_permission, request_permissions

        sdk = get_sdk_int()
        perms: list[str] = []
        if sdk >= 33:
            perms.append("android.permission.POST_NOTIFICATIONS")
        elif sdk <= 28:
            perms.extend(
                [
                    "android.permission.WRITE_EXTERNAL_STORAGE",
                    "android.permission.READ_EXTERNAL_STORAGE",
                ]
            )
        else:
            perms.append("android.permission.READ_EXTERNAL_STORAGE")

        missing = [p for p in perms if not check_permission(p)]
        if missing:
            if callback is not None:
                request_permissions(missing, callback)
            else:
                request_permissions(missing)
    except Exception:
        pass


def get_android_download_dir() -> str:
    """Return a guaranteed-writable downloads directory on Android or desktop."""
    if IS_ANDROID:
        try:
            from jnius import autoclass

            activity = _get_android_activity()
            Environment = autoclass("android.os.Environment")
            JavaString = autoclass("java.lang.String")
            ext_dir = activity.getExternalFilesDir(JavaString(str(Environment.DIRECTORY_DOWNLOADS)))
            if ext_dir is None:
                ext_dir = activity.getExternalFilesDir(None)
            if ext_dir is not None:
                target = Path(str(ext_dir.getAbsolutePath())) / "YTDownloader"
                target.mkdir(parents=True, exist_ok=True)
                return str(target)
        except Exception as exc:
            print(f"[YTDownloader] getExternalFilesDir fallback: {exc}")

        try:
            activity = _get_android_activity()
            internal = Path(str(activity.getFilesDir().getAbsolutePath())) / "Downloads"
            internal.mkdir(parents=True, exist_ok=True)
            return str(internal)
        except Exception as exc:
            print(f"[YTDownloader] getFilesDir fallback: {exc}")

    home_dl = Path.home() / "Downloads" / "YTDownloader"
    home_dl.mkdir(parents=True, exist_ok=True)
    return str(home_dl)


def get_android_settings_file() -> Path:
    """Return a writable settings JSON path on Android or desktop."""
    if IS_ANDROID:
        try:
            activity = _get_android_activity()
            return Path(str(activity.getFilesDir().getAbsolutePath())) / "settings.json"
        except Exception:
            pass
    return Path.home() / ".config" / "yt_downloader" / "android_settings.json"


def _guess_mime_type(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    overrides = {
        ".mp4": "video/mp4",
        ".mkv": "video/x-matroska",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".m4a": "audio/mp4",
        ".mp3": "audio/mpeg",
        ".opus": "audio/opus",
        ".ogg": "audio/ogg",
        ".wav": "audio/wav",
        ".flac": "audio/flac",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(file_path)
    return guessed or "application/octet-stream"


def publish_to_public_downloads(file_path: str) -> Optional[str]:
    """Export a downloaded file into Android's public Downloads/YTDownloader via MediaStore (API 29+)."""
    if not IS_ANDROID or not os.path.isfile(file_path):
        return None

    filename = os.path.basename(file_path)
    mime = _guess_mime_type(file_path)
    sdk = get_sdk_int()

    if sdk >= 29:
        try:
            from jnius import autoclass

            activity = _get_android_activity()
            resolver = activity.getContentResolver()
            ContentValues = autoclass("android.content.ContentValues")
            MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
            JavaString = autoclass("java.lang.String")
            JavaInteger = autoclass("java.lang.Integer")

            values = ContentValues()
            values.put("_display_name", JavaString(filename))
            values.put("mime_type", JavaString(mime))
            values.put("relative_path", JavaString("Download/YTDownloader"))
            values.put("is_pending", JavaInteger(1))

            item_uri = resolver.insert(MediaStoreDownloads.EXTERNAL_CONTENT_URI, values)
            if item_uri is None:
                print("[YTDownloader] MediaStore.Downloads insert returned None")
                return None

            out_stream = resolver.openOutputStream(item_uri)
            if out_stream is None:
                print("[YTDownloader] MediaStore openOutputStream returned None")
                return None

            try:
                with open(file_path, "rb") as src:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        out_stream.write(chunk)
                out_stream.flush()
            finally:
                out_stream.close()

            done_values = ContentValues()
            done_values.put("is_pending", JavaInteger(0))
            resolver.update(item_uri, done_values, None, None)
            uri_str = str(item_uri.toString())
            print(f"[YTDownloader] Exported to MediaStore: {uri_str}")
            return uri_str
        except Exception as exc:
            print(f"[YTDownloader] MediaStore export failed: {exc}")
            return None

    # API 24-28 fallback: direct copy to public Downloads if permitted
    try:
        from jnius import autoclass

        Environment = autoclass("android.os.Environment")
        pub_dir = Path(str(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS).getAbsolutePath())) / "YTDownloader"
        pub_dir.mkdir(parents=True, exist_ok=True)
        dest = pub_dir / filename
        if os.path.abspath(file_path) != os.path.abspath(str(dest)):
            shutil.copy2(file_path, dest)
        MediaScannerConnection = autoclass("android.media.MediaScannerConnection")
        MediaScannerConnection.scanFile(_get_android_activity(), [str(dest)], [mime], None)
        return str(dest)
    except Exception:
        return None


def open_media_uri(uri_or_path: str, file_path: str) -> tuple[bool, str]:
    """Attempt to open a downloaded media file with an Android viewer app via content:// URI."""
    if not IS_ANDROID:
        return False, f"Archivo en: {file_path}"

    try:
        from jnius import autoclass

        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        activity = _get_android_activity()
        mime = _guess_mime_type(file_path)

        content_uri_str = uri_or_path if (uri_or_path and uri_or_path.startswith("content://")) else None
        if not content_uri_str:
            content_uri_str = publish_to_public_downloads(file_path)

        if content_uri_str and content_uri_str.startswith("content://"):
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(content_uri_str), mime)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            activity.startActivity(Intent.createChooser(intent, "Abrir con"))
            return True, "Abriendo archivo..."
        return False, f"Guardado en: {file_path}"
    except Exception as exc:
        return False, f"No se pudo abrir automáticamente ({exc}). Ubicación: {file_path}"


def mux_av_android(
    video_path: str,
    audio_path: str,
    output_path: str,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """Losslessly mux MP4 video + M4A audio into a single MP4 using Android MediaExtractor + MediaMuxer."""
    if not IS_ANDROID:
        raise RuntimeError("Android MediaMuxer solo está disponible en Android.")

    from jnius import autoclass

    MediaExtractor = autoclass("android.media.MediaExtractor")
    MediaMuxer = autoclass("android.media.MediaMuxer")
    BufferInfo = autoclass("android.media.MediaCodec$BufferInfo")
    ByteBuffer = autoclass("java.nio.ByteBuffer")
    MediaFormat = autoclass("android.media.MediaFormat")

    tmp_output = f"{output_path}.mux_tmp.mp4"
    video_extractor = MediaExtractor()
    audio_extractor = MediaExtractor()
    muxer = None
    muxer_started = False

    try:
        video_extractor.setDataSource(video_path)
        audio_extractor.setDataSource(audio_path)

        v_track_src = -1
        v_format = None
        for idx in range(video_extractor.getTrackCount()):
            fmt = video_extractor.getTrackFormat(idx)
            mime = str(fmt.getString(MediaFormat.KEY_MIME) or "")
            if mime.startswith("video/"):
                v_track_src = idx
                v_format = fmt
                break

        a_track_src = -1
        a_format = None
        for idx in range(audio_extractor.getTrackCount()):
            fmt = audio_extractor.getTrackFormat(idx)
            mime = str(fmt.getString(MediaFormat.KEY_MIME) or "")
            if mime.startswith("audio/"):
                a_track_src = idx
                a_format = fmt
                break

        if v_track_src < 0 or a_track_src < 0 or v_format is None or a_format is None:
            raise RuntimeError("No se encontraron pistas de vídeo y audio válidas para combinar.")

        video_extractor.selectTrack(v_track_src)
        audio_extractor.selectTrack(a_track_src)

        muxer = MediaMuxer(tmp_output, 0)  # 0 == MUXER_OUTPUT_MPEG_4
        v_track_dst = muxer.addTrack(v_format)
        a_track_dst = muxer.addTrack(a_format)
        muxer.start()
        muxer_started = True

        buf = ByteBuffer.allocate(1024 * 1024)
        info = BufferInfo()

        def _copy_track(extractor, dst_track: int) -> None:
            last_pts = -1
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelledError("Descarga cancelada por el usuario.")
                buf.clear()
                sample_size = extractor.readSampleData(buf, 0)
                if sample_size < 0:
                    break
                pts = int(extractor.getSampleTime())
                if pts < 0:
                    pts = 0
                if pts < last_pts:
                    pts = last_pts
                last_pts = pts

                sample_flags = int(extractor.getSampleFlags())
                info.offset = 0
                info.size = sample_size
                info.presentationTimeUs = pts
                info.flags = 1 if (sample_flags & 1) else 0  # BUFFER_FLAG_KEY_FRAME
                muxer.writeSampleData(dst_track, buf, info)
                extractor.advance()

        _copy_track(video_extractor, v_track_dst)
        _copy_track(audio_extractor, a_track_dst)

        muxer.stop()
        muxer_started = False
        os.replace(tmp_output, output_path)
    except Exception:
        if os.path.exists(tmp_output):
            try:
                os.remove(tmp_output)
            except OSError:
                pass
        raise
    finally:
        if muxer is not None:
            try:
                if muxer_started:
                    muxer.stop()
            except Exception:
                pass
            try:
                muxer.release()
            except Exception:
                pass
        try:
            video_extractor.release()
        except Exception:
            pass
        try:
            audio_extractor.release()
        except Exception:
            pass


class DownloadWakeLock:
    """Context manager that holds an Android PARTIAL_WAKE_LOCK during background downloads."""

    def __init__(self, tag: str = "YTDownloader:DownloadLock") -> None:
        self._tag = tag
        self._lock = None

    def acquire(self) -> None:
        if not IS_ANDROID:
            return
        try:
            from jnius import autoclass

            Context = autoclass("android.content.Context")
            PowerManager = autoclass("android.os.PowerManager")
            activity = _get_android_activity()
            pm = activity.getSystemService(Context.POWER_SERVICE)
            self._lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, self._tag)
            self._lock.acquire(30 * 60 * 1000)  # 30-minute safety timeout
        except Exception:
            self._lock = None

    def release(self) -> None:
        if self._lock is not None:
            try:
                if self._lock.isHeld():
                    self._lock.release()
            except Exception:
                pass
            self._lock = None

    def __enter__(self) -> "DownloadWakeLock":
        self.acquire()
        return self

    def __exit__(self, *_args) -> None:
        self.release()


class DownloadNotifier:
    """Android status-bar notification helper for background download progress and completion."""

    CHANNEL_ID = "yt_downloader_progress"
    NOTIF_ID = 1001

    def __init__(self) -> None:
        self._manager = None
        self._channel_ready = False

    def _ensure_manager(self):
        if not IS_ANDROID:
            return None
        if self._manager is not None:
            return self._manager
        try:
            from jnius import autoclass

            Context = autoclass("android.content.Context")
            activity = _get_android_activity()
            self._manager = activity.getSystemService(Context.NOTIFICATION_SERVICE)
            if get_sdk_int() >= 26 and not self._channel_ready:
                NotificationChannel = autoclass("android.app.NotificationChannel")
                NotificationManager = autoclass("android.app.NotificationManager")
                channel = NotificationChannel(
                    self.CHANNEL_ID,
                    "Descargas de YT Downloader",
                    NotificationManager.IMPORTANCE_LOW,
                )
                channel.setDescription("Progreso de descargas en segundo plano")
                self._manager.createNotificationChannel(channel)
                self._channel_ready = True
            return self._manager
        except Exception:
            return None

    def _build_notification(self, title: str, text: str, progress: Optional[int], ongoing: bool):
        from jnius import autoclass

        activity = _get_android_activity()
        NotificationBuilder = autoclass("android.app.Notification$Builder")
        PendingIntent = autoclass("android.app.PendingIntent")
        Intent = autoclass("android.content.Intent")

        if get_sdk_int() >= 26:
            builder = NotificationBuilder(activity, self.CHANNEL_ID)
        else:
            builder = NotificationBuilder(activity)

        intent = Intent(activity, activity.getClass())
        intent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP)
        flags = PendingIntent.FLAG_UPDATE_CURRENT
        if get_sdk_int() >= 23:
            flags |= PendingIntent.FLAG_IMMUTABLE
        pending = PendingIntent.getActivity(activity, 0, intent, flags)

        builder.setContentTitle(title)
        builder.setContentText(text)
        builder.setSmallIcon(activity.getApplicationInfo().icon)
        builder.setContentIntent(pending)
        builder.setOngoing(ongoing)
        builder.setAutoCancel(not ongoing)
        if progress is not None:
            builder.setProgress(100, max(0, min(100, int(progress))), False)
        return builder.build()

    def notify_progress(self, title: str, text: str, percent: float) -> None:
        mgr = self._ensure_manager()
        if mgr is None:
            return
        try:
            notif = self._build_notification(title, text, int(percent), ongoing=True)
            mgr.notify(self.NOTIF_ID, notif)
        except Exception:
            pass

    def notify_done(self, title: str, text: str) -> None:
        mgr = self._ensure_manager()
        if mgr is None:
            return
        try:
            notif = self._build_notification(title, text, None, ongoing=False)
            mgr.notify(self.NOTIF_ID, notif)
        except Exception:
            pass

    def cancel(self) -> None:
        mgr = self._ensure_manager()
        if mgr is None:
            return
        try:
            mgr.cancel(self.NOTIF_ID)
        except Exception:
            pass
