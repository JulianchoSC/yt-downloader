# YT Downloader

Descargador de vídeos y audio de YouTube para **Linux** (PySide6 / Qt6) y **Android** (Kivy), compartiendo un núcleo común en Python (`core_downloader.py`) basado en `yt-dlp`, `FFprobe` y `FFmpeg`.

---

## Novedades v1.1.0

### Compatibilidad con DaVinci Resolve (Linux)
- **Diagnóstico real con FFprobe**: analiza los flujos descargados (códec de vídeo, formato de píxel, audio, `r_frame_rate` vs `avg_frame_rate` y variación de duración entre paquetes) para detectar archivos **VFR (Variable Frame Rate)** y códecs problemáticos en DaVinci Resolve (como AV1, VP9, 10-bit `yuv420p10le` u Opus en MP4).
- **Conversión automática VFR → CFR**: cuando se detecta VFR en descargas estándar, convierte automáticamente el vídeo a tasa de fotogramas constante (CFR) mediante `FFmpeg` (`-fps_mode cfr`), sin recodificar si el archivo ya es CFR.
- **Perfil «DaVinci Resolve Compatible»**: exporta directamente en **MP4 · H.264 (`libx264`, High) · `yuv420p` · AAC (48 kHz) · CFR** con **FPS seleccionable** (`Original CFR`, `23.976`, `24`, `25`, `29.97`, `30`, `50`, `59.94`, `60`), conservando todas las opciones de descarga originales en el perfil Estándar.

### Versión Android (`YT-Downloader-Android.apk`)
- **Código compartido**: reutiliza `core_downloader.py` para validación de URLs, análisis de formatos, selección de calidad, progreso y cancelación.
- **Funcionalidades completas**:
  - Introducir o pegar enlaces de YouTube y consultar formatos/resoluciones/FPS/códecs disponibles.
  - Seleccionar modo (**Vídeo + Audio**, **Solo Audio**, **Solo Vídeo**) y calidad/resolución.
  - Combinación nativa de vídeo MP4 (H.264) + audio M4A (AAC) en resoluciones HD mediante **`android.media.MediaMuxer`** sin necesidad de binario externo de FFmpeg.
  - Barra de progreso en tiempo real (porcentaje, tamaño, velocidad, ETA) y botón **Cancelar**.
  - Pestaña **Descargas** para consultar, abrir o eliminar archivos descargados.
- **Almacenamiento, permisos y segundo plano**:
  - Compatible con *Scoped Storage* (Android 10–14 / API 29+): guarda en almacenamiento externo de la app y exporta automáticamente a la carpeta pública `Descargas/YTDownloader` mediante `MediaStore.Downloads`.
  - Solicitud diferida de permisos en tiempo de ejecución (`POST_NOTIFICATIONS` en Android 13+, almacenamiento en API ≤ 28).
  - Ejecución en segundo plano con `on_pause()`, `PARTIAL_WAKE_LOCK` y notificaciones de progreso/finalización.
  - APK universal con soporte para `arm64-v8a` y `x86_64`.

---

## Arquitectura del proyecto

- `core_downloader.py`: núcleo multiplataforma (sin dependencias de Qt ni Kivy) para análisis de vídeos, opciones de `yt-dlp`, diagnóstico FFprobe, conversión FFmpeg (VFR→CFR y DaVinci Resolve) y gestión de archivos descargados.
- `downloader.py`: envoltorio Qt (`QThread`) para Linux sobre `core_downloader.py`.
- `main.py`, `ui_mainwindow.py`, `styles.py`: aplicación de escritorio Linux con PySide6 y temas dinámicos (Sistema, Oscuro, Claro, Dracula, Catppuccin).
- `android_main.py`, `android_platform.py`, `buildozer.spec`: aplicación móvil Android con Kivy y puente Java/Android (`pyjnius`).
- `tests/test_downloader.py`: pruebas unitarias, de interfaz Qt y de integración real con FFprobe/FFmpeg.

---

## Uso en Linux

### Requisitos
- Python 3.10+
- `ffmpeg` y `ffprobe` instalados en el sistema
- Dependencias Python (`PySide6`, `yt-dlp`)

### Ejecución desde código fuente
```bash
pip install -r requirements.txt
./run.sh
```

### Ejecutar pruebas
```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

### Compilar ejecutable de Linux
```bash
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --name YT-Downloader main.py
```

---

## Compilación de Android (APK)

Usando el contenedor oficial de Buildozer (sin sobrescribir `main.py` en el directorio de trabajo):
```bash
mkdir -p /tmp/yt_android_build
cp android_main.py /tmp/yt_android_build/main.py
cp core_downloader.py android_platform.py buildozer.spec yt-downloader.svg /tmp/yt_android_build/
docker run --rm -v /tmp/yt_android_build:/home/user/hostcwd kivy/buildozer:latest -v android debug
```

---

## Descargas (Releases)

Las compilaciones verificadas para **Linux** y **Android (APK)** están disponibles en la sección de [Releases](https://github.com/JulianchoSC/yt-downloader/releases).
