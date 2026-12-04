"""Main window UI for YT Downloader."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPainter, QPixmap, QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from downloader import (
    DownloadConfig,
    DownloadWorker,
    VideoAnalyzerWorker,
    VideoInfo,
    get_compatible_audio_formats,
    is_valid_url,
    load_settings,
    normalize_url,
    save_settings,
)
from styles import get_stylesheet


def _create_app_icon() -> QIcon:
    """Create a crisp vector-like crimson play icon for the window."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#FF3B5C"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 10, 56, 44, 14, 14)

    painter.setBrush(QColor("#FFFFFF"))
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF

    triangle = QPolygonF([
        QPointF(26, 21),
        QPointF(26, 43),
        QPointF(44, 32),
    ])
    painter.drawPolygon(triangle)
    painter.end()
    return QIcon(pixmap)


def _set_combo_by_data(combo: QComboBox, value: str) -> None:
    """Select the combo item whose userData matches value."""
    idx = combo.findData(value)
    if idx >= 0:
        combo.setCurrentIndex(idx)


class MainWindow(QMainWindow):
    """Main application window for YT Downloader."""

    WIDE_BREAKPOINT = 980

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("YT Downloader")
        self.setWindowIcon(_create_app_icon())
        self.setMinimumSize(740, 620)
        self.resize(1120, 720)

        self._settings = load_settings()
        self._analyzer_worker: Optional[VideoAnalyzerWorker] = None
        self._download_worker: Optional[DownloadWorker] = None
        self._is_wide_layout: Optional[bool] = None

        self._build_ui()
        self._apply_saved_settings()
        self._connect_signals()
        self._update_control_states()
        self._apply_responsive_layout(self.width() >= self.WIDE_BREAKPOINT)

    def _build_ui(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.setCentralWidget(scroll)

        central = QWidget()
        central.setObjectName("ScrollContent")
        scroll.setWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # --- Header ---
        header_layout = QHBoxLayout()
        header_layout.setSpacing(12)

        logo_label = QLabel()
        logo_label.setPixmap(_create_app_icon().pixmap(38, 38))
        logo_label.setFixedSize(40, 40)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        app_title = QLabel("YT Downloader")
        app_title.setObjectName("AppTitle")
        app_subtitle = QLabel("Descarga vídeos y audio de YouTube con control total de formato, resolución y códec")
        app_subtitle.setObjectName("AppSubtitle")
        title_col.addWidget(app_title)
        title_col.addWidget(app_subtitle)

        header_layout.addWidget(logo_label)
        header_layout.addLayout(title_col, 1)

        theme_box = QHBoxLayout()
        theme_box.setSpacing(8)
        theme_lbl = QLabel("Tema:")
        theme_lbl.setObjectName("FieldLabel")
        self.theme_combo = QComboBox()
        self.theme_combo.setFixedHeight(36)
        self.theme_combo.setMinimumWidth(165)
        self.theme_combo.addItem("Sistema (Auto)", "system")
        self.theme_combo.addItem("Oscuro", "dark")
        self.theme_combo.addItem("Claro", "light")
        self.theme_combo.addItem("Dracula", "dracula")
        self.theme_combo.addItem("Catppuccin", "catppuccin")
        theme_box.addWidget(theme_lbl)
        theme_box.addWidget(self.theme_combo)
        header_layout.addLayout(theme_box)

        root.addLayout(header_layout)

        # --- Responsive Body Container ---
        self._body_layout = QHBoxLayout()
        self._body_layout.setSpacing(14)

        self._left_panel = QWidget()
        self._left_layout = QVBoxLayout(self._left_panel)
        self._left_layout.setContentsMargins(0, 0, 0, 0)
        self._left_layout.setSpacing(14)

        self._right_panel = QWidget()
        self._right_layout = QVBoxLayout(self._right_panel)
        self._right_layout.setContentsMargins(0, 0, 0, 0)
        self._right_layout.setSpacing(14)

        self._body_layout.addWidget(self._left_panel, 5)
        self._body_layout.addWidget(self._right_panel, 4)
        root.addLayout(self._body_layout, 1)

        # --- URL Card ---
        self.url_card = QFrame()
        self.url_card.setObjectName("Card")
        url_layout = QVBoxLayout(self.url_card)
        url_layout.setContentsMargins(16, 14, 16, 14)
        url_layout.setSpacing(10)

        url_header = QLabel("Enlace de YouTube")
        url_header.setObjectName("SectionTitle")
        url_layout.addWidget(url_header)

        url_row = QHBoxLayout()
        url_row.setSpacing(8)

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.youtube.com/watch?v=...")
        self.url_input.setClearButtonEnabled(True)

        self.paste_btn = QPushButton("Pegar")
        self.paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.analyze_btn = QPushButton("Analizar")
        self.analyze_btn.setObjectName("SecondaryAccent")
        self.analyze_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        url_row.addWidget(self.url_input, 1)
        url_row.addWidget(self.paste_btn)
        url_row.addWidget(self.analyze_btn)
        url_layout.addLayout(url_row)

        self.playlist_checkbox = QCheckBox("Permitir descargar lista de reproducción completa (playlist)")
        url_layout.addWidget(self.playlist_checkbox)

        # --- Video Preview Card ---
        self.preview_card = QFrame()
        self.preview_card.setObjectName("PreviewCard")
        preview_layout = QHBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(16, 14, 16, 14)
        preview_layout.setSpacing(16)

        self.thumb_label = QLabel("Sin vista previa")
        self.thumb_label.setObjectName("ThumbnailLabel")
        self.thumb_label.setFixedSize(210, 118)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setScaledContents(False)

        info_col = QVBoxLayout()
        info_col.setSpacing(6)

        self.video_title_label = QLabel("Pega un enlace y pulsa «Analizar» (o descarga directamente)")
        self.video_title_label.setObjectName("VideoTitle")
        self.video_title_label.setWordWrap(True)

        self.video_meta_label = QLabel("Canal: —  ·  Duración: —  ·  Vistas: —")
        self.video_meta_label.setObjectName("VideoMeta")

        self.video_badges_label = QLabel("Formatos detectados: —")
        self.video_badges_label.setObjectName("BadgeLabel")
        self.video_badges_label.setWordWrap(True)
        self.video_badges_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.video_badges_label.setVisible(False)

        info_col.addWidget(self.video_title_label)
        info_col.addWidget(self.video_meta_label)
        info_col.addWidget(self.video_badges_label)
        info_col.addStretch(1)

        preview_layout.addWidget(self.thumb_label)
        preview_layout.addLayout(info_col, 1)

        # --- Options Card ---
        self.options_card = QFrame()
        self.options_card.setObjectName("Card")
        options_outer = QVBoxLayout(self.options_card)
        options_outer.setContentsMargins(16, 14, 16, 14)
        options_outer.setSpacing(12)

        options_title = QLabel("Opciones de descarga")
        options_title.setObjectName("SectionTitle")
        options_outer.addWidget(options_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(14)

        self.mode_combo = self._make_combo()
        self.mode_combo.addItem("Vídeo + Audio", "video_audio")
        self.mode_combo.addItem("Solo Audio", "audio_only")
        self.mode_combo.addItem("Solo Vídeo (sin audio)", "video_only")

        self.resolution_combo = self._make_combo()
        self.resolution_combo.addItem("Mejor disponible", "best")
        self.resolution_combo.addItem("2160p (4K UHD)", "2160")
        self.resolution_combo.addItem("1440p (2K QHD)", "1440")
        self.resolution_combo.addItem("1080p (Full HD)", "1080")
        self.resolution_combo.addItem("720p (HD)", "720")
        self.resolution_combo.addItem("480p (SD)", "480")
        self.resolution_combo.addItem("360p", "360")
        self.resolution_combo.addItem("240p", "240")
        self.resolution_combo.addItem("144p", "144")

        self.video_format_combo = self._make_combo()
        self.video_format_combo.addItem("MP4 (.mp4)", "mp4")
        self.video_format_combo.addItem("MKV (.mkv)", "mkv")
        self.video_format_combo.addItem("WEBM (.webm)", "webm")
        self.video_format_combo.addItem("MOV (.mov)", "mov")

        self.video_codec_combo = self._make_combo()
        self.video_codec_combo.addItem("Automático (Mejor)", "auto")
        self.video_codec_combo.addItem("H.264 (AVC1)", "avc1")
        self.video_codec_combo.addItem("H.265 (HEVC)", "hevc")
        self.video_codec_combo.addItem("VP9", "vp9")
        self.video_codec_combo.addItem("AV1", "av01")

        self.audio_format_combo = self._make_combo()
        self.audio_format_combo.addItem("Automático (Original)", "auto")
        self.audio_format_combo.addItem("AAC (.m4a)", "aac")
        self.audio_format_combo.addItem("MP3 (.mp3)", "mp3")
        self.audio_format_combo.addItem("OPUS (.opus)", "opus")
        self.audio_format_combo.addItem("FLAC (Sin pérdida)", "flac")
        self.audio_format_combo.addItem("WAV (Sin compresión)", "wav")
        self.audio_format_combo.addItem("VORBIS (.ogg)", "vorbis")

        self.audio_quality_combo = self._make_combo()
        self.audio_quality_combo.addItem("Mejor disponible (VBR)", "0")
        self.audio_quality_combo.addItem("320 kbps (Máxima)", "320")
        self.audio_quality_combo.addItem("256 kbps (Alta)", "256")
        self.audio_quality_combo.addItem("192 kbps (Estándar)", "192")
        self.audio_quality_combo.addItem("128 kbps (Compacta)", "128")

        self.export_profile_combo = self._make_combo()
        self.export_profile_combo.addItem("Estándar (Original)", "standard")
        self.export_profile_combo.addItem("DaVinci Resolve Compatible", "davinci_resolve")

        self.davinci_fps_combo = self._make_combo()
        self.davinci_fps_combo.addItem("Original (CFR)", "auto")
        self.davinci_fps_combo.addItem("23.976 fps (Cine NTSC)", "23.976")
        self.davinci_fps_combo.addItem("24 fps (Cine)", "24")
        self.davinci_fps_combo.addItem("25 fps (PAL)", "25")
        self.davinci_fps_combo.addItem("29.97 fps (NTSC)", "29.97")
        self.davinci_fps_combo.addItem("30 fps", "30")
        self.davinci_fps_combo.addItem("50 fps (PAL)", "50")
        self.davinci_fps_combo.addItem("59.94 fps (NTSC)", "59.94")
        self.davinci_fps_combo.addItem("60 fps", "60")

        grid.addLayout(self._make_field_group("Perfil de exportación", self.export_profile_combo), 0, 0)
        grid.addLayout(self._make_field_group("FPS (CFR / DaVinci)", self.davinci_fps_combo), 0, 1)
        grid.addLayout(self._make_field_group("Modo de descarga", self.mode_combo), 1, 0)
        grid.addLayout(self._make_field_group("Resolución de vídeo", self.resolution_combo), 1, 1)
        grid.addLayout(self._make_field_group("Formato de vídeo (Contenedor)", self.video_format_combo), 2, 0)
        grid.addLayout(self._make_field_group("Códec de vídeo", self.video_codec_combo), 2, 1)
        grid.addLayout(self._make_field_group("Formato de audio", self.audio_format_combo), 3, 0)
        grid.addLayout(self._make_field_group("Calidad de audio", self.audio_quality_combo), 3, 1)

        options_outer.addLayout(grid)

        self.auto_fix_vfr_checkbox = QCheckBox(
            "Detectar y convertir VFR a CFR automáticamente (FFprobe + FFmpeg)"
        )
        self.auto_fix_vfr_checkbox.setChecked(True)
        options_outer.addWidget(self.auto_fix_vfr_checkbox)

        self.davinci_info_label = QLabel(
            "Perfil DaVinci Resolve: exporta en MP4 · H.264 · yuv420p · AAC (48 kHz) · CFR constante."
        )
        self.davinci_info_label.setObjectName("BadgeLabel")
        self.davinci_info_label.setWordWrap(True)
        self.davinci_info_label.setVisible(False)
        options_outer.addWidget(self.davinci_info_label)

        self.compat_warning_label = QLabel()
        self.compat_warning_label.setStyleSheet("color: #F59E0B; font-size: 11.5px;")
        self.compat_warning_label.setWordWrap(True)
        self.compat_warning_label.setVisible(False)
        options_outer.addWidget(self.compat_warning_label)

        # Output folder row
        folder_label = self._make_field_label("Carpeta de destino")
        options_outer.addWidget(folder_label)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)

        self.folder_input = QLineEdit()
        self.folder_input.setReadOnly(True)

        self.browse_btn = QPushButton("Explorar...")
        self.browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.open_folder_btn = QPushButton("Abrir carpeta")
        self.open_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        folder_row.addWidget(self.folder_input, 1)
        folder_row.addWidget(self.browse_btn)
        folder_row.addWidget(self.open_folder_btn)
        options_outer.addLayout(folder_row)

        # --- Progress & Actions Card ---
        self.progress_card = QFrame()
        self.progress_card.setObjectName("Card")
        progress_layout = QVBoxLayout(self.progress_card)
        progress_layout.setContentsMargins(16, 14, 16, 14)
        progress_layout.setSpacing(10)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Listo para descargar")
        self.status_label.setStyleSheet("font-weight: 600; color: #E2E8F0;")
        self.percent_label = QLabel("0.0%")
        self.percent_label.setStyleSheet("font-weight: 700; color: #FF6B84;")
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.percent_label)
        progress_layout.addLayout(status_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        progress_layout.addWidget(self.progress_bar)

        stats_row = QHBoxLayout()
        self.size_stat_label = QLabel("Tamaño: —")
        self.size_stat_label.setObjectName("VideoMeta")
        self.speed_stat_label = QLabel("Velocidad: —")
        self.speed_stat_label.setObjectName("VideoMeta")
        self.eta_stat_label = QLabel("Restante: —")
        self.eta_stat_label.setObjectName("VideoMeta")
        stats_row.addWidget(self.size_stat_label)
        stats_row.addStretch(1)
        stats_row.addWidget(self.speed_stat_label)
        stats_row.addStretch(1)
        stats_row.addWidget(self.eta_stat_label)
        progress_layout.addLayout(stats_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.cancel_btn = QPushButton("Cancelar")
        self.cancel_btn.setObjectName("DangerButton")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.download_btn = QPushButton("Descargar ahora")
        self.download_btn.setObjectName("PrimaryButton")
        self.download_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        btn_row.addStretch(1)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.download_btn)
        progress_layout.addLayout(btn_row)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(92)
        self.log_box.setPlaceholderText("Registro de actividad...")
        progress_layout.addWidget(self.log_box)

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                layout.removeWidget(widget)

    def _apply_responsive_layout(self, is_wide: bool) -> None:
        if self._is_wide_layout == is_wide:
            return
        self._is_wide_layout = is_wide

        self._clear_layout(self._left_layout)
        self._clear_layout(self._right_layout)

        if is_wide:
            self._left_layout.addWidget(self.url_card)
            self._left_layout.addWidget(self.preview_card)
            self._left_layout.addWidget(self.progress_card)
            self._left_layout.addStretch(1)

            self._right_layout.addWidget(self.options_card)
            self._right_layout.addStretch(1)
            self._right_panel.setVisible(True)
        else:
            self._left_layout.addWidget(self.url_card)
            self._left_layout.addWidget(self.preview_card)
            self._left_layout.addWidget(self.options_card)
            self._left_layout.addWidget(self.progress_card)
            self._left_layout.addStretch(1)
            self._right_panel.setVisible(False)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_responsive_layout(self.width() >= self.WIDE_BREAKPOINT)

    @staticmethod
    def _make_field_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("FieldLabel")
        lbl.setFixedHeight(18)
        lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return lbl

    @staticmethod
    def _make_combo() -> QComboBox:
        combo = QComboBox()
        combo.setFixedHeight(40)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return combo

    def _make_field_group(self, label_text: str, widget: QWidget) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addWidget(self._make_field_label(label_text))
        box.addWidget(widget)
        return box

    def _apply_saved_settings(self) -> None:
        self.folder_input.setText(self._settings["output_dir"])
        _set_combo_by_data(self.export_profile_combo, self._settings.get("export_profile", "standard"))
        _set_combo_by_data(self.davinci_fps_combo, self._settings.get("davinci_fps", "auto"))
        self.auto_fix_vfr_checkbox.setChecked(bool(self._settings.get("auto_fix_vfr", True)))
        _set_combo_by_data(self.mode_combo, self._settings.get("mode", "video_audio"))
        _set_combo_by_data(self.resolution_combo, self._settings.get("resolution", "1080"))
        _set_combo_by_data(self.video_format_combo, self._settings.get("video_format", "mp4"))
        _set_combo_by_data(self.video_codec_combo, self._settings.get("video_codec", "auto"))
        _set_combo_by_data(self.audio_format_combo, self._settings.get("audio_format", "auto"))
        _set_combo_by_data(self.audio_quality_combo, self._settings.get("audio_quality", "192"))
        _set_combo_by_data(self.theme_combo, self._settings.get("theme", "system"))

    def _save_current_settings(self) -> None:
        save_settings(
            {
                "output_dir": self.folder_input.text(),
                "export_profile": self.export_profile_combo.currentData(),
                "davinci_fps": self.davinci_fps_combo.currentData(),
                "auto_fix_vfr": self.auto_fix_vfr_checkbox.isChecked(),
                "mode": self.mode_combo.currentData(),
                "resolution": self.resolution_combo.currentData(),
                "video_format": self.video_format_combo.currentData(),
                "video_codec": self.video_codec_combo.currentData(),
                "audio_format": self.audio_format_combo.currentData(),
                "audio_quality": self.audio_quality_combo.currentData(),
                "theme": self.theme_combo.currentData(),
            }
        )

    def _connect_signals(self) -> None:
        self.paste_btn.clicked.connect(self._on_paste_clicked)
        self.analyze_btn.clicked.connect(self._on_analyze_clicked)
        self.url_input.returnPressed.connect(self._on_analyze_clicked)
        self.browse_btn.clicked.connect(self._on_browse_clicked)
        self.open_folder_btn.clicked.connect(self._on_open_folder_clicked)
        self.download_btn.clicked.connect(self._on_download_clicked)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)

        for combo in (
            self.export_profile_combo,
            self.davinci_fps_combo,
            self.mode_combo,
            self.resolution_combo,
            self.video_format_combo,
            self.video_codec_combo,
            self.audio_format_combo,
            self.audio_quality_combo,
        ):
            combo.currentIndexChanged.connect(self._on_options_changed)

        self.auto_fix_vfr_checkbox.toggled.connect(self._on_options_changed)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)

    def _on_theme_changed(self) -> None:
        theme_key = self.theme_combo.currentData() or "system"
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(theme_key))
        self._save_current_settings()

    def _on_options_changed(self) -> None:
        self._update_control_states()
        self._save_current_settings()

    def _update_control_states(self) -> None:
        profile = self.export_profile_combo.currentData() or "standard"
        mode = self.mode_combo.currentData()
        vfmt = self.video_format_combo.currentData()
        afmt = self.audio_format_combo.currentData()

        is_audio_only = mode == "audio_only"
        is_video_only = mode == "video_only"
        is_davinci = (profile == "davinci_resolve") and (not is_audio_only)

        self.export_profile_combo.setEnabled(not is_audio_only)
        self.davinci_fps_combo.setEnabled(is_davinci)
        self.auto_fix_vfr_checkbox.setEnabled((not is_audio_only) and (not is_davinci))
        self.davinci_info_label.setVisible(is_davinci)

        self.resolution_combo.setEnabled(not is_audio_only)
        self.video_format_combo.setEnabled((not is_audio_only) and (not is_davinci))
        self.video_codec_combo.setEnabled((not is_audio_only) and (not is_davinci))

        self.audio_format_combo.setEnabled((not is_video_only) and (not is_davinci))
        is_lossless = (not is_davinci) and (afmt in ("flac", "wav"))
        self.audio_quality_combo.setEnabled((not is_video_only) and (not is_lossless))

        if (not is_davinci) and mode == "video_audio" and afmt != "auto":
            supported = get_compatible_audio_formats(vfmt)
            if afmt not in supported:
                self.compat_warning_label.setText(
                    f"Aviso: El contenedor {vfmt.upper()} no admite audio {afmt.upper()} de forma nativa. "
                    f"Se mantendrá el audio original compatible o cambia el formato de vídeo a MKV."
                )
                self.compat_warning_label.setVisible(True)
                return

        self.compat_warning_label.setVisible(False)

    def _append_log(self, text: str) -> None:
        self.log_box.appendPlainText(text)

    def _on_paste_clicked(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard:
            text = clipboard.text().strip()
            if text:
                self.url_input.setText(text)

    def _on_browse_clicked(self) -> None:
        current = self.folder_input.text() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta de destino",
            current,
        )
        if chosen:
            self.folder_input.setText(chosen)
            self._save_current_settings()

    def _on_open_folder_clicked(self) -> None:
        folder = self.folder_input.text()
        if folder and Path(folder).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        else:
            QMessageBox.warning(self, "Carpeta no encontrada", "La carpeta seleccionada no existe todavía.")

    def _on_analyze_clicked(self) -> None:
        raw_url = self.url_input.text()
        if not is_valid_url(raw_url):
            QMessageBox.warning(self, "Enlace inválido", "Por favor, introduce una URL válida de YouTube.")
            return

        if self._analyzer_worker and self._analyzer_worker.isRunning():
            return

        self.analyze_btn.setEnabled(False)
        self.analyze_btn.setText("Analizando...")
        self.status_label.setText("Obteniendo información del vídeo...")
        self._append_log(f"Analizando: {normalize_url(raw_url)}")

        self._analyzer_worker = VideoAnalyzerWorker(
            raw_url,
            allow_playlist=self.playlist_checkbox.isChecked(),
        )
        self._analyzer_worker.finished_ok.connect(self._on_analyze_finished)
        self._analyzer_worker.failed.connect(self._on_analyze_failed)
        self._analyzer_worker.start()

    def _on_analyze_finished(self, info: VideoInfo) -> None:
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Analizar")
        self.status_label.setText("Análisis completado")

        title_prefix = f"[Playlist · {info.playlist_count} vídeos] " if info.is_playlist else ""
        self.video_title_label.setText(f"{title_prefix}{info.title}")
        self.video_meta_label.setText(
            f"Canal: {info.channel}  ·  Duración: {info.duration_str}  ·  Vistas: {info.view_count_str}"
        )

        if info.available_resolutions:
            current_res = self.resolution_combo.currentData()
            res_labels = {
                2160: "2160p (4K UHD)",
                1440: "1440p (2K QHD)",
                1080: "1080p (Full HD)",
                720: "720p (HD)",
                480: "480p (SD)",
                360: "360p",
                240: "240p",
                144: "144p",
            }
            self.resolution_combo.blockSignals(True)
            self.resolution_combo.clear()
            self.resolution_combo.addItem("Mejor disponible", "best")
            for r in info.available_resolutions:
                self.resolution_combo.addItem(res_labels.get(r, f"{r}p"), str(r))
            idx = self.resolution_combo.findData(current_res)
            self.resolution_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.resolution_combo.blockSignals(False)

        badges: list[str] = []
        if info.available_resolutions:
            top_res = [f"{r}p" for r in info.available_resolutions[:4]]
            badges.append("Resoluciones: " + ", ".join(top_res))
        if info.available_fps:
            fps_txt = ", ".join(f"{f}fps" for f in info.available_fps[:3])
            badges.append("FPS: " + fps_txt)
        if info.available_codecs:
            badges.append("Códecs: " + ", ".join(info.available_codecs))
        if badges:
            self.video_badges_label.setText("  |  ".join(badges))
            self.video_badges_label.setVisible(True)
        else:
            self.video_badges_label.setVisible(False)

        if info.thumbnail_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(info.thumbnail_bytes):
                scaled = pixmap.scaled(
                    self.thumb_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.thumb_label.setPixmap(scaled)
        else:
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText("Sin miniatura")

        self._append_log(f"Vídeo listo: {info.title}")

    def _on_analyze_failed(self, error_msg: str) -> None:
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Analizar")
        self.status_label.setText("Error al analizar")
        self._append_log(error_msg)
        QMessageBox.critical(self, "Error de análisis", error_msg)

    def _set_downloading_state(self, active: bool) -> None:
        self.download_btn.setEnabled(not active)
        self.cancel_btn.setEnabled(active)
        self.analyze_btn.setEnabled(not active)
        self.url_input.setEnabled(not active)
        self.paste_btn.setEnabled(not active)
        self.browse_btn.setEnabled(not active)

    def _on_download_clicked(self) -> None:
        raw_url = self.url_input.text()
        if not is_valid_url(raw_url):
            QMessageBox.warning(self, "Enlace inválido", "Por favor, introduce una URL válida de YouTube.")
            return

        output_dir = self.folder_input.text().strip()
        if not output_dir:
            QMessageBox.warning(self, "Carpeta requerida", "Selecciona una carpeta de destino.")
            return

        if self._download_worker and self._download_worker.isRunning():
            return

        config = DownloadConfig(
            url=normalize_url(raw_url),
            output_dir=output_dir,
            mode=self.mode_combo.currentData(),
            resolution=self.resolution_combo.currentData(),
            video_format=self.video_format_combo.currentData(),
            video_codec=self.video_codec_combo.currentData(),
            audio_format=self.audio_format_combo.currentData(),
            audio_quality=self.audio_quality_combo.currentData(),
            allow_playlist=self.playlist_checkbox.isChecked(),
            export_profile=self.export_profile_combo.currentData() or "standard",
            davinci_fps=self.davinci_fps_combo.currentData() or "auto",
            auto_fix_vfr=self.auto_fix_vfr_checkbox.isChecked(),
        )

        self.progress_bar.setValue(0)
        self.percent_label.setText("0.0%")
        self.size_stat_label.setText("Tamaño: —")
        self.speed_stat_label.setText("Velocidad: —")
        self.eta_stat_label.setText("Restante: —")
        self._set_downloading_state(True)

        self._download_worker = DownloadWorker(config)
        self._download_worker.progress_changed.connect(self._on_download_progress)
        self._download_worker.status_changed.connect(self.status_label.setText)
        self._download_worker.log_message.connect(self._append_log)
        self._download_worker.finished_ok.connect(self._on_download_finished)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.start()

    def _on_cancel_clicked(self) -> None:
        if self._download_worker and self._download_worker.isRunning():
            self.cancel_btn.setEnabled(False)
            self.status_label.setText("Cancelando descarga...")
            self._download_worker.cancel()

    def _on_download_progress(self, percent: float, size_str: str, speed_str: str, eta_str: str) -> None:
        self.progress_bar.setValue(int(percent * 10))
        self.percent_label.setText(f"{percent:.1f}%")
        self.size_stat_label.setText(f"Tamaño: {size_str}")
        self.speed_stat_label.setText(f"Velocidad: {speed_str}")
        self.eta_stat_label.setText(f"Restante: {eta_str}")

    def _on_download_finished(self, output_dir: str) -> None:
        self._set_downloading_state(False)
        self.progress_bar.setValue(1000)
        self.percent_label.setText("100.0%")
        self._append_log(f"Archivo guardado en: {output_dir}")
        QMessageBox.information(
            self,
            "Descarga completada",
            f"La descarga ha finalizado correctamente.\nGuardado en:\n{output_dir}",
        )

    def _on_download_failed(self, error_msg: str) -> None:
        self._set_downloading_state(False)
        self._append_log(error_msg)
        if "cancelada" not in error_msg.lower():
            QMessageBox.critical(self, "Error en la descarga", error_msg)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._download_worker and self._download_worker.isRunning():
            self._download_worker.cancel()
            self._download_worker.wait(3000)
        if self._analyzer_worker and self._analyzer_worker.isRunning():
            self._analyzer_worker.wait(2000)
        super().closeEvent(event)
