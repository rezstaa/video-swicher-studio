# Video Switcher Studio

Aplikasi Video Switcher real-time untuk Windows berbasis Python & PySide6 yang mendukung Display Capture (DXGI / mss), Kamera & USB Video Capture (Iriun Webcam #1-#4, Camo, UVC/HDMI Capture), Window Capture spesifik, Input & Output NDI, File Video/Gambar, serta output langsung ke **NDI**, **OBS Virtual Camera**, atau **OBS Window Capture**.

aplikasi ini untuk membantu pergantian kamera dengan mudah.
budget jika tidak memeiliki video swicher yang notabene harganya mahal

## Fitur Utama
- **Multi-Source Input (5+ slot dinamis):**
  - **Display Capture:** DXGI Desktop Duplication (`dxcam`) dengan fallback `mss`.
  - **Camera & USB Video Capture:** Deteksi DirectShow COM (`ICreateDevEnum`), FFmpeg `dshow`, serta registry Windows (termasuk Iriun Webcam #1-#4 dan USB HDMI Capture) dengan pilihan resolusi per kamera, fallback OpenCV DirectShow/MSMF, serta auto-deteksi hotplug USB (`WM_DEVICECHANGE`).
  - **Specific Window Capture:** Menangkap jendela aplikasi tertentu secara langsung.
  - **NDI Input & Output:** Menerima dan mengirim stream NDI (`Processing.NDI.Lib.x64.dll`), default output `1080p @ 30fps`, dilengkapi dialog diagnostik NDI (mDNS, NDI Access Manager groups, & Windows Firewall check untuk EasyWorship 7 / OBS).
  - **Video & Image Playback:** Pemutaran file video (MP4/MKV/MOV/AVI/WEBM/dll.) dengan Play/Pause/Restart/Loop serta hardware decode (D3D11VA / NVIDIA NVDEC jika tersedia).
- **Switching & Broadcast Controls:**
  - Preview (PVW) & Program (PGM), `CUT`, `AUTO` (Fade, Wipe Left, Wipe Right, Slide Push), `FTB` (Fade to Black), `Picture-in-Picture (PiP)`, dan `Direct Cut`.
  - Proteksi mouse scroll wheel pada dropdown pilihan input serta penyaringan otomatis input yang sedang dipakai channel lain.
- **Fleksibilitas Output:**
  - **NDI Output** (OBS Studio / EasyWorship 7), **OBS Virtual Camera** (`pyvirtualcam`), **OBS Window Capture (Clean Feed)**, atau **NDI + OBS Virtual Camera**.

## Struktur Project
- `main.py` — Entry point aplikasi (`--smoke-test` didukung).
- `switcher/`
  - `devices.py` — Deteksi monitor, kamera/USB capture, window, resolusi kamera, dan source NDI.
  - `sources.py` — Thread capture per sumber (Display, Camera/USB, Window, Video File, NDI, Image, Test Pattern).
  - `compositor.py` — Engine komposisi Program/Preview, transisi, PiP, FTB, dan output routing.
  - `outputs.py` — Output NDI (`ctypes`), diagnostik NDI/Firewall, dan OBS Virtual Camera.
  - `hwaccel.py` — Deteksi akselerasi hardware (OpenGL, DXGI, NVIDIA NVDEC, D3D11VA).
  - `ui.py` — Antarmuka PySide6 modern & kontrol switcher.
- `assets/` — Ikon aplikasi (`logo.png`, `logo.ico`).
- `video swicher.bat` — Menjalankan aplikasi lewat `.venv\Scripts\python.exe`.
- `build_exe.bat` & `Video Switcher.spec` — Build executable Windows (`Video Switcher.exe`).
- `fix_ndi_easyworship.ps1` — Script helper PowerShell (Run as Administrator) untuk membuka aturan Windows Firewall NDI bagi EasyWorship 7 & Video Switcher.
- `verify_switcher.py` & `stress_test.py` — Pengujian fungsional & stress test.

## Instalasi & Menjalankan dari Source (Windows)
1. Pastikan Python 3.11+ terpasang, lalu buat virtual environment dan install dependensi:
   ```bat
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Jalankan aplikasi:
   ```bat
   "video swicher.bat"
   ```
   *(atau `.\.venv\Scripts\python.exe main.py`)*

## Build ke `.exe`
Jalankan:
```bat
build_exe.bat
```
Hasil build (`Video Switcher.exe` dan `_internal\`) akan disalin ke folder utama project.
