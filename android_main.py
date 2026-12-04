"""Kivy-based Android application for YT Downloader, reusing core_downloader."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from typing import Optional

from android_platform import (
    IS_ANDROID,
    DownloadNotifier,
    DownloadWakeLock,
    configure_ssl_certs,
    get_android_download_dir,
    get_android_settings_file,
    mux_av_android,
    open_media_uri,
    publish_to_public_downloads,
    request_android_permissions,
)

# Configure CA certificates before any yt-dlp/urllib network call on Android.
configure_ssl_certs()

import yt_dlp
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.logger import Logger
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from core_downloader import (
    DownloadCancelledError,
    DownloadConfig,
    VideoInfo,
    analyze_video_url,
    download_video,
    format_bytes,
    is_valid_url,
    list_downloaded_files,
    load_settings,
    normalize_url,
    save_settings,
)

Window.clearcolor = (0.051, 0.059, 0.078, 1)  # #0D0F14
Window.softinput_mode = "below_target"


COLOR_CARD = (0.094, 0.110, 0.149, 1)
COLOR_INPUT = (0.063, 0.075, 0.106, 1)
COLOR_BTN = (0.133, 0.157, 0.220, 1)
COLOR_ACCENT = (1.0, 0.231, 0.361, 1)
COLOR_ACCENT_ALT = (0.212, 0.451, 0.902, 1)
COLOR_DANGER = (0.839, 0.227, 0.267, 1)
COLOR_TEXT = (0.953, 0.965, 0.984, 1)
COLOR_MUTED = (0.620, 0.675, 0.761, 1)
COLOR_OK = (0.204, 0.827, 0.600, 1)


class CardBox(BoxLayout):
    """Rounded dark card container."""

    def __init__(self, bg_color=COLOR_CARD, radius: float = 12, **kwargs) -> None:
        super().__init__(**kwargs)
        self._bg_color = bg_color
        self._radius = radius
        with self.canvas.before:
            self._color_instr = Color(*self._bg_color)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(self._radius)])
        self.bind(pos=self._update_rect, size=self._update_rect)

    def _update_rect(self, *_args) -> None:
        self._rect.pos = self.pos
        self._rect.size = self.size


def _make_wrapped_label(
    text: str,
    font_size_sp: float = 13,
    color=COLOR_TEXT,
    bold: bool = False,
    halign: str = "left",
) -> Label:
    lbl = Label(
        text=text,
        font_size=sp(font_size_sp),
        color=color,
        bold=bold,
        halign=halign,
        valign="top",
        size_hint_y=None,
    )

    def _sync_width(instance, width) -> None:
        instance.text_size = (max(width - dp(4), dp(20)), None)

    def _sync_height(instance, texture_size) -> None:
        instance.height = max(texture_size[1] + dp(4), dp(20))

    lbl.bind(width=_sync_width, texture_size=_sync_height)
    return lbl


def _make_button(
    text: str,
    bg_color=COLOR_BTN,
    height_dp: float = 44,
    bold: bool = True,
    font_size_sp: float = 14,
    size_hint_x: float = 1.0,
) -> Button:
    return Button(
        text=text,
        size_hint_y=None,
        size_hint_x=size_hint_x,
        height=dp(height_dp),
        bold=bold,
        font_size=sp(font_size_sp),
        background_normal="",
        background_color=bg_color,
        color=COLOR_TEXT,
    )


class YTDownloaderMobile(BoxLayout):
    """Main Android mobile UI with Download & Downloaded Files tabs."""

    MODE_LABELS = {
        "Vídeo + Audio": "video_audio",
        "Solo Audio": "audio_only",
        "Solo Vídeo": "video_only",
    }
    MODE_TO_LABEL = {v: k for k, v in MODE_LABELS.items()}

    AUDIO_FMT_LABELS = {
        "M4A (AAC)": "aac",
        "WEBM (OPUS)": "opus",
    }
    AUDIO_TO_LABEL = {v: k for k, v in AUDIO_FMT_LABELS.items()}

    def __init__(self, **kwargs) -> None:
        super().__init__(orientation="vertical", padding=dp(12), spacing=dp(10), **kwargs)

        self._download_dir = get_android_download_dir()
        self._settings_file = get_android_settings_file()
        self._settings = load_settings(self._settings_file, default_dir=self._download_dir)
        self._cancel_event: Optional[threading.Event] = None
        self._is_downloading = False
        self._is_analyzing = False
        self._notifier = DownloadNotifier()
        self._last_notif_ts = 0.0
        self._published_uris: dict[str, str] = {}
        self._current_video_title = "YT Downloader"

        self._build_header()
        self._build_tabs()
        self._build_download_view()
        self._build_files_view()

        self._content_host = BoxLayout(orientation="vertical")
        self.add_widget(self._content_host)

        self._apply_saved_settings()
        self._switch_tab("download")
        self._refresh_files_count()

    def _build_header(self) -> None:
        header = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(52), spacing=dp(2))
        title = Label(
            text="YT Downloader",
            font_size=sp(22),
            bold=True,
            color=COLOR_TEXT,
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(30),
        )
        title.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
        subtitle = Label(
            text="Vídeo y audio de YouTube para Android",
            font_size=sp(12),
            color=COLOR_MUTED,
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(20),
        )
        subtitle.bind(size=lambda inst, sz: setattr(inst, "text_size", sz))
        header.add_widget(title)
        header.add_widget(subtitle)
        self.add_widget(header)

    def _build_tabs(self) -> None:
        tab_bar = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(42), spacing=dp(8))
        self.tab_download_btn = _make_button("Descargar", bg_color=COLOR_ACCENT, height_dp=42)
        self.tab_files_btn = _make_button("Descargas (0)", bg_color=COLOR_BTN, height_dp=42)
        self.tab_download_btn.bind(on_release=lambda _x: self._switch_tab("download"))
        self.tab_files_btn.bind(on_release=lambda _x: self._switch_tab("files"))
        tab_bar.add_widget(self.tab_download_btn)
        tab_bar.add_widget(self.tab_files_btn)
        self.add_widget(tab_bar)

    def _build_download_view(self) -> None:
        self.download_scroll = ScrollView(do_scroll_x=False, bar_width=dp(4))
        container = BoxLayout(
            orientation="vertical",
            spacing=dp(10),
            size_hint_y=None,
            padding=(0, dp(2), 0, dp(16)),
        )
        container.bind(minimum_height=container.setter("height"))

        # --- URL Card ---
        url_card = CardBox(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None)
        url_card.bind(minimum_height=url_card.setter("height"))
        url_card.add_widget(_make_wrapped_label("ENLACE DE YOUTUBE", font_size_sp=11, color=COLOR_MUTED, bold=True))

        self.url_input = TextInput(
            hint_text="https://www.youtube.com/watch?v=...",
            multiline=False,
            size_hint_y=None,
            height=dp(44),
            padding=(dp(10), dp(10)),
            font_size=sp(14),
            background_normal="",
            background_active="",
            background_color=COLOR_INPUT,
            foreground_color=COLOR_TEXT,
            hint_text_color=COLOR_MUTED,
            cursor_color=COLOR_ACCENT,
        )
        url_card.add_widget(self.url_input)

        url_btns = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(42))
        self.paste_btn = _make_button("Pegar", bg_color=COLOR_BTN, height_dp=42, size_hint_x=0.38)
        self.analyze_btn = _make_button("Analizar formatos", bg_color=COLOR_ACCENT_ALT, height_dp=42, size_hint_x=0.62)
        self.paste_btn.bind(on_release=self._on_paste_pressed)
        self.analyze_btn.bind(on_release=self._on_analyze_pressed)
        url_btns.add_widget(self.paste_btn)
        url_btns.add_widget(self.analyze_btn)
        url_card.add_widget(url_btns)
        container.add_widget(url_card)

        # --- Video Info Preview Card ---
        info_card = CardBox(orientation="vertical", padding=dp(12), spacing=dp(4), size_hint_y=None)
        info_card.bind(minimum_height=info_card.setter("height"))
        info_card.add_widget(_make_wrapped_label("INFORMACIÓN DEL VÍDEO", font_size_sp=11, color=COLOR_MUTED, bold=True))
        self.info_title_lbl = _make_wrapped_label(
            "Pega un enlace y pulsa «Analizar formatos» o descarga directamente.",
            font_size_sp=14,
            color=COLOR_TEXT,
            bold=True,
        )
        self.info_meta_lbl = _make_wrapped_label("Canal: —  ·  Duración: —  ·  Vistas: —", font_size_sp=12, color=COLOR_MUTED)
        self.info_formats_lbl = _make_wrapped_label("Formatos: —", font_size_sp=12, color=COLOR_OK)
        info_card.add_widget(self.info_title_lbl)
        info_card.add_widget(self.info_meta_lbl)
        info_card.add_widget(self.info_formats_lbl)
        container.add_widget(info_card)

        # --- Options Card ---
        opts_card = CardBox(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None)
        opts_card.bind(minimum_height=opts_card.setter("height"))
        opts_card.add_widget(_make_wrapped_label("OPCIONES Y CALIDAD", font_size_sp=11, color=COLOR_MUTED, bold=True))

        opts_card.add_widget(_make_wrapped_label("Modo de descarga", font_size_sp=12, color=COLOR_MUTED))
        self.mode_spinner = Spinner(
            text="Vídeo + Audio",
            values=("Vídeo + Audio", "Solo Audio", "Solo Vídeo"),
            size_hint_y=None,
            height=dp(44),
            font_size=sp(14),
            background_normal="",
            background_color=COLOR_BTN,
            color=COLOR_TEXT,
        )
        self.mode_spinner.bind(text=self._on_option_changed)
        opts_card.add_widget(self.mode_spinner)

        opts_card.add_widget(_make_wrapped_label("Calidad / Resolución", font_size_sp=12, color=COLOR_MUTED))
        self.res_spinner = Spinner(
            text="720p",
            values=("Mejor", "1080p", "720p", "480p", "360p", "240p"),
            size_hint_y=None,
            height=dp(44),
            font_size=sp(14),
            background_normal="",
            background_color=COLOR_BTN,
            color=COLOR_TEXT,
        )
        self.res_spinner.bind(text=self._on_option_changed)
        opts_card.add_widget(self.res_spinner)

        opts_card.add_widget(_make_wrapped_label("Formato de audio (Solo Audio)", font_size_sp=12, color=COLOR_MUTED))
        self.audio_fmt_spinner = Spinner(
            text="M4A (AAC)",
            values=("M4A (AAC)", "WEBM (OPUS)"),
            size_hint_y=None,
            height=dp(44),
            font_size=sp(14),
            background_normal="",
            background_color=COLOR_BTN,
            color=COLOR_TEXT,
        )
        self.audio_fmt_spinner.bind(text=self._on_option_changed)
        opts_card.add_widget(self.audio_fmt_spinner)
        container.add_widget(opts_card)

        # --- Action & Progress Card ---
        prog_card = CardBox(orientation="vertical", padding=dp(12), spacing=dp(8), size_hint_y=None)
        prog_card.bind(minimum_height=prog_card.setter("height"))

        action_row = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(48))
        self.download_btn = _make_button("Descargar", bg_color=COLOR_ACCENT, height_dp=48, size_hint_x=0.65)
        self.cancel_btn = _make_button("Cancelar", bg_color=COLOR_DANGER, height_dp=48, size_hint_x=0.35)
        self.cancel_btn.disabled = True
        self.download_btn.bind(on_release=self._on_download_pressed)
        self.cancel_btn.bind(on_release=self._on_cancel_pressed)
        action_row.add_widget(self.download_btn)
        action_row.add_widget(self.cancel_btn)
        prog_card.add_widget(action_row)

        self.progress_bar = ProgressBar(max=100, value=0, size_hint_y=None, height=dp(16))
        prog_card.add_widget(self.progress_bar)

        self.status_label = _make_wrapped_label("Listo para descargar", font_size_sp=13, color=COLOR_TEXT, bold=True)
        self.stats_label = _make_wrapped_label("Progreso: 0.0%  ·  Tamaño: —  ·  Velocidad: —", font_size_sp=12, color=COLOR_MUTED)
        self.log_label = _make_wrapped_label(f"Carpeta: {self._download_dir}", font_size_sp=11, color=COLOR_MUTED)
        prog_card.add_widget(self.status_label)
        prog_card.add_widget(self.stats_label)
        prog_card.add_widget(self.log_label)
        container.add_widget(prog_card)

        self.download_scroll.add_widget(container)

    def _build_files_view(self) -> None:
        self.files_view = BoxLayout(orientation="vertical", spacing=dp(8))

        top_card = CardBox(orientation="horizontal", padding=dp(10), spacing=dp(8), size_hint_y=None, height=dp(58))
        self.files_dir_label = _make_wrapped_label(
            f"Archivos en app y Descargas/YTDownloader",
            font_size_sp=12,
            color=COLOR_MUTED,
        )
        refresh_btn = _make_button("Actualizar", bg_color=COLOR_ACCENT_ALT, height_dp=38, size_hint_x=0.34, font_size_sp=13)
        refresh_btn.bind(on_release=lambda _x: self._refresh_files_list())
        top_card.add_widget(self.files_dir_label)
        top_card.add_widget(refresh_btn)
        self.files_view.add_widget(top_card)

        self.files_feedback_label = _make_wrapped_label("", font_size_sp=12, color=COLOR_OK)
        self.files_feedback_label.height = 0
        self.files_view.add_widget(self.files_feedback_label)

        self.files_scroll = ScrollView(do_scroll_x=False, bar_width=dp(4))
        self.files_list_box = BoxLayout(
            orientation="vertical",
            spacing=dp(8),
            size_hint_y=None,
            pos_hint={"top": 1},
            padding=(0, dp(2), 0, dp(16)),
        )
        self.files_list_box.bind(minimum_height=self.files_list_box.setter("height"))
        self.files_scroll.add_widget(self.files_list_box)
        self.files_view.add_widget(self.files_scroll)

    def _switch_tab(self, tab_name: str) -> None:
        self._content_host.clear_widgets()
        if tab_name == "files":
            self.tab_download_btn.background_color = COLOR_BTN
            self.tab_files_btn.background_color = COLOR_ACCENT
            self._content_host.add_widget(self.files_view)
            self._refresh_files_list()
        else:
            self.tab_download_btn.background_color = COLOR_ACCENT
            self.tab_files_btn.background_color = COLOR_BTN
            self._content_host.add_widget(self.download_scroll)

    def _apply_saved_settings(self) -> None:
        saved_mode = self._settings.get("mode", "video_audio")
        self.mode_spinner.text = self.MODE_TO_LABEL.get(saved_mode, "Vídeo + Audio")

        saved_res = self._settings.get("resolution", "720")
        res_text = "Mejor" if saved_res == "best" else f"{saved_res}p"
        if res_text in self.res_spinner.values:
            self.res_spinner.text = res_text

        saved_audio = self._settings.get("audio_format", "aac")
        self.audio_fmt_spinner.text = self.AUDIO_TO_LABEL.get(saved_audio, "M4A (AAC)")
        self._update_option_states()

    def _update_option_states(self) -> None:
        mode = self.MODE_LABELS.get(self.mode_spinner.text, "video_audio")
        self.res_spinner.disabled = mode == "audio_only"
        self.audio_fmt_spinner.disabled = mode != "audio_only"

    def _on_option_changed(self, *_args) -> None:
        self._update_option_states()
        mode = self.MODE_LABELS.get(self.mode_spinner.text, "video_audio")
        res = "best" if self.res_spinner.text == "Mejor" else self.res_spinner.text.replace("p", "")
        afmt = self.AUDIO_FMT_LABELS.get(self.audio_fmt_spinner.text, "aac")
        self._settings.update(
            {
                "output_dir": self._download_dir,
                "mode": mode,
                "resolution": res,
                "audio_format": afmt,
            }
        )
        save_settings(self._settings, self._settings_file)

    def _on_paste_pressed(self, _btn) -> None:
        try:
            text = (Clipboard.paste() or "").strip()
            if text:
                self.url_input.text = text
                self._set_status("Enlace pegado desde el portapapeles.")
            else:
                self._set_status("El portapapeles está vacío.")
        except Exception as exc:
            self._set_status(f"No se pudo leer el portapapeles: {exc}")

    def _set_status(self, text: str, percent: Optional[float] = None, stats: Optional[str] = None) -> None:
        def _apply(_dt) -> None:
            self.status_label.text = text
            if percent is not None:
                self.progress_bar.value = max(0.0, min(100.0, percent))
            if stats is not None:
                self.stats_label.text = stats

        Clock.schedule_once(_apply)

    def _set_log(self, text: str) -> None:
        Clock.schedule_once(lambda _dt: setattr(self.log_label, "text", text))

    def _set_busy_controls(self, downloading: bool, analyzing: bool) -> None:
        def _apply(_dt) -> None:
            self._is_downloading = downloading
            self._is_analyzing = analyzing
            self.download_btn.disabled = downloading or analyzing
            self.analyze_btn.disabled = downloading or analyzing
            self.paste_btn.disabled = downloading
            self.url_input.disabled = downloading
            self.cancel_btn.disabled = not downloading
            self.analyze_btn.text = "Analizando..." if analyzing else "Analizar formatos"

        Clock.schedule_once(_apply)

    def _on_analyze_pressed(self, _btn) -> None:
        raw_url = self.url_input.text.strip()
        if not is_valid_url(raw_url):
            self._set_status("Introduce una URL válida de YouTube.")
            return
        if self._is_analyzing or self._is_downloading:
            return

        self._set_busy_controls(downloading=False, analyzing=True)
        self._set_status("Analizando formatos disponibles...")
        threading.Thread(target=self._run_analyze, args=(raw_url,), daemon=True).start()

    def _run_analyze(self, raw_url: str) -> None:
        try:
            info = analyze_video_url(raw_url, allow_playlist=False, fetch_thumbnail=False)
            self._current_video_title = info.title
            Clock.schedule_once(lambda _dt: self._apply_video_info(info))
            self._set_status("Análisis completado. Selecciona calidad y pulsa Descargar.")
        except yt_dlp.utils.DownloadError as exc:
            self._set_status(f"No se pudo analizar: {exc}")
        except Exception as exc:
            self._set_status(f"Error al analizar: {exc}")
        finally:
            self._set_busy_controls(downloading=False, analyzing=False)

    def _apply_video_info(self, info: VideoInfo) -> None:
        self.info_title_lbl.text = info.title
        self.info_meta_lbl.text = f"Canal: {info.channel}  ·  Duración: {info.duration_str}  ·  {info.view_count_str}"

        parts: list[str] = []
        if info.available_resolutions:
            res_values = ["Mejor"] + [f"{r}p" for r in info.available_resolutions]
            current = self.res_spinner.text
            self.res_spinner.values = tuple(res_values)
            if current in res_values:
                self.res_spinner.text = current
            elif "720p" in res_values:
                self.res_spinner.text = "720p"
            else:
                self.res_spinner.text = res_values[0]
            parts.append("Resoluciones: " + ", ".join(f"{r}p" for r in info.available_resolutions[:5]))
        if info.available_fps:
            parts.append("FPS: " + ", ".join(f"{f}" for f in info.available_fps[:3]))
        if info.available_codecs:
            parts.append("Códecs: " + ", ".join(info.available_codecs))
        if info.available_audio_formats:
            parts.append("Audio: " + ", ".join(info.available_audio_formats))

        self.info_formats_lbl.text = " | ".join(parts) if parts else "Formatos estándar disponibles"

    def _on_download_pressed(self, _btn) -> None:
        raw_url = self.url_input.text.strip()
        if not is_valid_url(raw_url):
            self._set_status("Introduce una URL válida de YouTube.")
            return
        if self._is_downloading:
            return

        mode = self.MODE_LABELS.get(self.mode_spinner.text, "video_audio")
        res = "best" if self.res_spinner.text == "Mejor" else self.res_spinner.text.replace("p", "")
        afmt = self.AUDIO_FMT_LABELS.get(self.audio_fmt_spinner.text, "aac")

        config = DownloadConfig(
            url=normalize_url(raw_url),
            output_dir=self._download_dir,
            mode=mode,
            resolution=res,
            video_format="mp4",
            video_codec="avc1",
            audio_format=afmt if mode == "audio_only" else "auto",
            audio_quality="192",
            allow_playlist=False,
            export_profile="standard",
            auto_fix_vfr=False,
        )

        self._cancel_event = threading.Event()
        self._last_notif_ts = 0.0
        self._set_busy_controls(downloading=True, analyzing=False)
        self._set_status("Iniciando descarga...", percent=0.0, stats="Progreso: 0.0%  ·  Tamaño: —  ·  Velocidad: —")
        threading.Thread(target=self._run_download, args=(config, self._cancel_event), daemon=True).start()

    def _on_cancel_pressed(self, _btn) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.cancel_btn.disabled = True
            self._set_status("Cancelando descarga...")

    def _run_download(self, config: DownloadConfig, cancel_event: threading.Event) -> None:
        def on_progress(percent: float, size_str: str, speed_str: str, eta_str: str) -> None:
            stats = f"Progreso: {percent:.1f}%  ·  {size_str}  ·  {speed_str}  ·  ETA: {eta_str}"
            self._set_status(f"Descargando... {percent:.1f}%", percent=percent, stats=stats)
            now = time.monotonic()
            if now - self._last_notif_ts >= 0.6 or percent >= 100.0:
                self._last_notif_ts = now
                self._notifier.notify_progress(
                    self._current_video_title[:45],
                    f"{percent:.0f}% · {size_str} · {speed_str}",
                    percent,
                )

        def on_status(msg: str) -> None:
            self._set_status(msg)

        def on_log(msg: str) -> None:
            Logger.info(f"YTDownloader: {msg}")
            self._set_log(msg)

        with DownloadWakeLock():
            try:
                self._notifier.notify_progress("YT Downloader", "Iniciando descarga...", 0)
                files = download_video(
                    config=config,
                    progress_cb=on_progress,
                    status_cb=on_status,
                    log_cb=on_log,
                    cancel_event=cancel_event,
                    android_muxer=mux_av_android if IS_ANDROID else None,
                )

                if cancel_event.is_set():
                    raise DownloadCancelledError("Descarga cancelada por el usuario.")

                exported_count = 0
                for fp in files:
                    uri = publish_to_public_downloads(fp)
                    if uri:
                        self._published_uris[fp] = uri
                        exported_count += 1

                last_name = os.path.basename(files[0]) if files else "archivo"
                summary = f"¡Completado! {last_name}"
                if exported_count > 0:
                    self._set_log(f"Guardado en Descargas/YTDownloader y en la app ({last_name})")
                elif files:
                    self._set_log(f"Guardado en: {files[0]}")

                self._set_status(summary, percent=100.0, stats="Progreso: 100.0%  ·  Descarga finalizada")
                self._notifier.notify_done("Descarga completada", last_name)
                Clock.schedule_once(lambda _dt: self._refresh_files_count())
            except DownloadCancelledError:
                self._set_status("Descarga cancelada", percent=0.0, stats="Operación cancelada por el usuario")
                self._set_log("Descarga cancelada.")
                self._notifier.cancel()
            except yt_dlp.utils.DownloadError as exc:
                msg = str(exc)
                if "cancelada" in msg.lower():
                    self._set_status("Descarga cancelada", percent=0.0)
                    self._notifier.cancel()
                else:
                    self._set_status(f"Error de descarga: {msg}")
                    self._set_log(msg)
                    self._notifier.notify_done("Error en descarga", msg[:80])
            except Exception as exc:
                self._set_status(f"Error: {exc}")
                self._set_log(str(exc))
                self._notifier.notify_done("Error en descarga", str(exc)[:80])
            finally:
                self._set_busy_controls(downloading=False, analyzing=False)

    def _refresh_files_count(self) -> None:
        items = list_downloaded_files(self._download_dir)
        self.tab_files_btn.text = f"Descargas ({len(items)})"

    def _refresh_files_list(self) -> None:
        self.files_list_box.clear_widgets()
        items = list_downloaded_files(self._download_dir)
        self.tab_files_btn.text = f"Descargas ({len(items)})"

        if not items:
            empty_card = CardBox(orientation="vertical", padding=dp(16), size_hint_y=None)
            empty_card.bind(minimum_height=empty_card.setter("height"))
            empty_card.add_widget(
                _make_wrapped_label(
                    "Todavía no hay archivos descargados.\nDescarga un vídeo o audio desde la pestaña «Descargar».",
                    font_size_sp=13,
                    color=COLOR_MUTED,
                    halign="center",
                )
            )
            self.files_list_box.add_widget(empty_card)
            return

        for item in items:
            card = CardBox(orientation="vertical", padding=dp(10), spacing=dp(6), size_hint_y=None)
            card.bind(minimum_height=card.setter("height"))

            tag = "[VÍDEO]" if item.media_type == "video" else ("[AUDIO]" if item.media_type == "audio" else "[ARCHIVO]")
            dt_str = datetime.fromtimestamp(item.modified_ts).strftime("%Y-%m-%d %H:%M")

            card.add_widget(_make_wrapped_label(f"{tag} {item.name}", font_size_sp=13, color=COLOR_TEXT, bold=True))
            card.add_widget(
                _make_wrapped_label(
                    f"{format_bytes(item.size_bytes)}  ·  {item.extension.upper()}  ·  {dt_str}",
                    font_size_sp=11.5,
                    color=COLOR_MUTED,
                )
            )

            btns = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(36))
            open_btn = _make_button("Abrir", bg_color=COLOR_ACCENT_ALT, height_dp=36, font_size_sp=12.5, size_hint_x=0.55)
            del_btn = _make_button("Eliminar", bg_color=COLOR_DANGER, height_dp=36, font_size_sp=12.5, size_hint_x=0.45)

            open_btn.bind(on_release=lambda _b, p=item.path: self._on_open_file(p))
            del_btn.bind(on_release=lambda _b, p=item.path: self._on_delete_file(p))
            btns.add_widget(open_btn)
            btns.add_widget(del_btn)
            card.add_widget(btns)

            self.files_list_box.add_widget(card)

    def _on_open_file(self, file_path: str) -> None:
        uri = self._published_uris.get(file_path, "")
        _ok, msg = open_media_uri(uri, file_path)
        self.files_feedback_label.text = msg

    def _on_delete_file(self, file_path: str) -> None:
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
            self._published_uris.pop(file_path, None)
            self.files_feedback_label.text = f"Eliminado: {os.path.basename(file_path)}"
        except OSError as exc:
            self.files_feedback_label.text = f"No se pudo eliminar: {exc}"
        self._refresh_files_list()


class YTDownloaderApp(App):
    """Kivy application wrapper supporting Android background execution."""

    def build(self) -> YTDownloaderMobile:
        self.title = "YT Downloader"
        self.root_widget = YTDownloaderMobile()
        return self.root_widget

    def on_start(self) -> None:
        """Request missing Android runtime permissions only after the UI loop has started."""
        Clock.schedule_once(lambda _dt: request_android_permissions(), 0.8)

    def on_pause(self) -> bool:
        """Keep the app alive in the background so active downloads continue."""
        return True

    def on_resume(self) -> None:
        """Refresh UI and downloaded files badge when returning to foreground."""
        if hasattr(self, "root_widget"):
            Clock.schedule_once(lambda _dt: self.root_widget._refresh_files_count())
            Clock.schedule_once(lambda _dt: Window.canvas.ask_update(), 0.1)


if __name__ == "__main__":
    YTDownloaderApp().run()
