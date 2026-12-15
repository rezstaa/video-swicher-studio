"""Hardware acceleration capabilities & multi-vendor GPU config (NVIDIA NVDEC/CUDA, AMD/Intel D3D11VA, DXGI, OpenGL)."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import Structure, byref, sizeof, wintypes
from dataclasses import dataclass
from typing import List

_CACHED_HW_INFO: "HWAccelInfo | None" = None


class _DISPLAY_DEVICEW(Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


def _detect_gpu_adapters() -> List[str]:
    names: List[str] = []
    if sys.platform == "win32":
        try:
            u32 = ctypes.windll.user32
            dd = _DISPLAY_DEVICEW()
            dd.cb = sizeof(_DISPLAY_DEVICEW)
            i = 0
            while u32.EnumDisplayDevicesW(None, i, byref(dd), 0):
                s = dd.DeviceString.strip()
                if s and s not in names:
                    names.append(s)
                i += 1
        except Exception:
            pass
    if not names:
        try:
            import cv2

            if cv2.ocl.haveOpenCL():
                dev = cv2.ocl.Device.getDefault()
                if dev and dev.name():
                    names.append(dev.name())
        except Exception:
            pass
    return names


@dataclass(frozen=True)
class HWAccelInfo:
    dxgi_available: bool
    nvdec_available: bool
    d3d11va_available: bool
    opengl_available: bool
    cuda_opencv_available: bool
    is_nvidia: bool
    gpu_name: str
    decoders: tuple[str, ...]

    @property
    def summary_label(self) -> str:
        parts = []
        if self.opengl_available:
            parts.append("OpenGL")
        if self.dxgi_available:
            parts.append("DXGI")
        if self.nvdec_available:
            parts.append("NVDEC")
        elif self.d3d11va_available:
            parts.append("D3D11VA")
        if self.cuda_opencv_available:
            parts.append("CUDA")
        return "GPU: " + (" + ".join(parts) if parts else "CPU")


def detect_hw_capabilities() -> HWAccelInfo:
    global _CACHED_HW_INFO
    if _CACHED_HW_INFO is not None:
        return _CACHED_HW_INFO

    adapters = _detect_gpu_adapters()
    gpu_name = " / ".join(adapters) if adapters else "GPU"
    joined_low = gpu_name.lower()
    is_nvidia = "nvidia" in joined_low or "geforce" in joined_low or "rtx" in joined_low or "quadro" in joined_low

    dxgi_ok = False
    try:
        import dxcam  # noqa: F401

        dxgi_ok = True
    except Exception:
        dxgi_ok = False

    hw_devs: set[str] = set()
    try:
        from av.codec.hwaccel import hwdevices_available

        hw_devs = set(hwdevices_available())
    except Exception:
        hw_devs = set()

    d3d11_ok = "d3d11va" in hw_devs
    nvdec_ok = ("cuda" in hw_devs) and is_nvidia

    decoders: List[str] = []
    if nvdec_ok:
        decoders.append("cuda")
    if d3d11_ok:
        decoders.append("d3d11va")

    gl_ok = False
    try:
        from PySide6.QtOpenGLWidgets import QOpenGLWidget  # noqa: F401

        gl_ok = os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
    except Exception:
        gl_ok = False

    info = HWAccelInfo(
        dxgi_available=dxgi_ok,
        nvdec_available=nvdec_ok,
        d3d11va_available=d3d11_ok,
        opengl_available=gl_ok,
        cuda_opencv_available=False,
        is_nvidia=is_nvidia,
        gpu_name=gpu_name,
        decoders=tuple(decoders),
    )
    _CACHED_HW_INFO = info
    return info
