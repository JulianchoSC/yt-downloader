[app]
title = YT Downloader
package.name = ytdownloader
package.domain = org.julianchosc
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,svg
version = 1.0.2
requirements = python3,kivy,yt-dlp,openssl,certifi
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,WRITE_EXTERNAL_STORAGE,READ_EXTERNAL_STORAGE
android.api = 33
android.minapi = 24
android.archs = arm64-v8a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
