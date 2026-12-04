[app]
title = YT Downloader
package.name = ytdownloader
package.domain = org.julianchosc
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,svg
source.exclude_dirs = tests,dist,build,.git,.github,__pycache__,.buildozer,bin
source.exclude_patterns = ui_mainwindow.py,styles.py,downloader.py
version = 1.1.0
requirements = python3,kivy,pyjnius,yt-dlp,openssl,certifi,charset_normalizer==3.3.2
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,ACCESS_NETWORK_STATE,WAKE_LOCK,POST_NOTIFICATIONS,WRITE_EXTERNAL_STORAGE,READ_EXTERNAL_STORAGE
android.api = 33
android.minapi = 24
android.archs = arm64-v8a, x86_64
android.allow_backup = True
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
