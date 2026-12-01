"""Kivy-based Android entry point for YT Downloader."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import yt_dlp
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

Window.clearcolor = (0.051, 0.059, 0.078, 1)  # #0D0F14


def get_android_download_dir() -> str:
    """Return the Downloads directory on Android or desktop."""
    android_dl = Path("/storage/emulated/0/Download")
    if android_dl.exists():
        return str(android_dl)
    home_dl = Path.home() / "Downloads"
    home_dl.mkdir(parents=True, exist_ok=True)
    return str(home_dl)


class YTDownloaderMobile(BoxLayout):
    """Main mobile layout for YT Downloader."""

    def __init__(self, **kwargs) -> None:
        super().__init__(orientation="vertical", padding=20, spacing=14, **kwargs)

        self.add_widget(
            Label(
                text="YT Downloader",
                font_size="24sp",
                bold=True,
                size_hint_y=None,
                height=44,
                color=(0.97, 0.98, 0.99, 1),
            )
        )

        self.url_input = TextInput(
            hint_text="Pega aquí el enlace de YouTube...",
            multiline=False,
            size_hint_y=None,
            height=48,
            background_color=(0.08, 0.10, 0.14, 1),
            foreground_color=(0.95, 0.96, 0.98, 1),
            cursor_color=(1, 0.23, 0.36, 1),
        )
        self.add_widget(self.url_input)

        self.mode_spinner = Spinner(
            text="Vídeo + Audio",
            values=("Vídeo + Audio", "Solo Audio"),
            size_hint_y=None,
            height=46,
            background_color=(0.12, 0.14, 0.20, 1),
        )
        self.add_widget(self.mode_spinner)

        self.res_spinner = Spinner(
            text="1080p",
            values=("Mejor", "1080p", "720p", "480p", "360p"),
            size_hint_y=None,
            height=46,
            background_color=(0.12, 0.14, 0.20, 1),
        )
        self.add_widget(self.res_spinner)

        self.fmt_spinner = Spinner(
            text="MP4",
            values=("MP4", "MKV", "WEBM", "MP3", "M4A", "OPUS"),
            size_hint_y=None,
            height=46,
            background_color=(0.12, 0.14, 0.20, 1),
        )
        self.add_widget(self.fmt_spinner)

        self.download_btn = Button(
            text="Descargar ahora",
            size_hint_y=None,
            height=52,
            bold=True,
            background_normal="",
            background_color=(1.0, 0.23, 0.36, 1),
        )
        self.download_btn.bind(on_press=self.start_download)
        self.add_widget(self.download_btn)

        self.progress = ProgressBar(max=100, value=0, size_hint_y=None, height=20)
        self.add_widget(self.progress)

        self.status_label = Label(
            text="Listo para descargar",
            size_hint_y=None,
            height=36,
            color=(0.60, 0.65, 0.72, 1),
        )
        self.add_widget(self.status_label)

    def _set_status(self, text: str, percent: float | None = None) -> None:
        def _update(_dt) -> None:
            self.status_label.text = text
            if percent is not None:
                self.progress.value = percent

        Clock.schedule_once(_update)

    def start_download(self, _instance) -> None:
        url = self.url_input.text.strip()
        if not url:
            self._set_status("Introduce una URL válida.")
            return

        self.download_btn.disabled = True
        self._set_status("Iniciando descarga...", 0)
        threading.Thread(target=self._run_download, args=(url,), daemon=True).start()

    def _run_download(self, url: str) -> None:
        out_dir = get_android_download_dir()
        mode = self.mode_spinner.text
        res = self.res_spinner.text.replace("p", "")
        fmt = self.fmt_spinner.text.lower()

        def hook(d: dict) -> None:
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                dl = d.get("downloaded_bytes") or 0
                pct = (dl / total * 100.0) if total > 0 else 0.0
                self._set_status(f"Descargando... {pct:.1f}%", pct)
            elif d.get("status") == "finished":
                self._set_status("Procesando archivo...", 100)

        opts: dict = {
            "outtmpl": os.path.join(out_dir, "%(title)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "noprogress": True,
            "progress_hooks": [hook],
        }

        if mode == "Solo Audio":
            opts["format"] = "bestaudio/best"
            if fmt in ("mp3", "m4a", "opus"):
                opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio", "preferredcodec": fmt}
                ]
        else:
            if res == "Mejor":
                opts["format"] = "bestvideo+bestaudio/best"
            else:
                opts["format"] = f"bestvideo[height<={res}]+bestaudio/best[height<={res}]/best"
            if fmt in ("mp4", "mkv", "webm"):
                opts["merge_output_format"] = fmt

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            self._set_status(f"¡Completado! Guardado en {out_dir}", 100)
        except Exception as exc:
            self._set_status(f"Error: {exc}")
        finally:
            Clock.schedule_once(lambda _dt: setattr(self.download_btn, "disabled", False))


class YTDownloaderApp(App):
    """Kivy application wrapper."""

    def build(self) -> YTDownloaderMobile:
        self.title = "YT Downloader"
        return YTDownloaderMobile()


if __name__ == "__main__":
    YTDownloaderApp().run()
