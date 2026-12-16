"""Output backends for sending Program video into OBS Studio: NDI Stream & OBS Virtual Camera."""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import (
    POINTER,
    Structure,
    byref,
    c_bool,
    c_char_p,
    c_float,
    c_int,
    c_int64,
    c_uint32,
    c_void_p,
)
from pathlib import Path
from typing import Optional

import cv2
import numpy as np


class _NDISource(Structure):
    _fields_ = [
        ("p_ndi_name", c_char_p),
        ("p_url_address", c_char_p),
    ]


class _NDISendCreate(Structure):
    _fields_ = [
        ("p_ndi_name", c_char_p),
        ("p_groups", c_char_p),
        ("clock_video", c_bool),
        ("clock_audio", c_bool),
    ]


class _NDIVideoFrameV2(Structure):
    _fields_ = [
        ("xres", c_int),
        ("yres", c_int),
        ("FourCC", c_uint32),
        ("frame_rate_N", c_int),
        ("frame_rate_D", c_int),
        ("picture_aspect_ratio", c_float),
        ("frame_format_type", c_int),
        ("timecode", c_int64),
        ("p_data", c_void_p),
        ("line_stride_in_bytes", c_int),
        ("p_metadata", c_char_p),
        ("timestamp", c_int64),
    ]


def find_ndi_dll() -> Optional[str]:
    """Locate Processing.NDI.Lib.x64.dll if NDI Runtime / NDI Tools is installed."""
    candidates = []
    for env_var in ("NDI_RUNTIME_DIR_V6", "NDI_RUNTIME_DIR_V5", "NDI_RUNTIME_DIR_V4"):
        val = os.environ.get(env_var)
        if val:
            candidates.append(Path(val) / "Processing.NDI.Lib.x64.dll")
    candidates.extend(
        [
            Path(r"C:\Program Files\NDI\NDI 6 Tools\Runtime\Processing.NDI.Lib.x64.dll"),
            Path(r"C:\Program Files\NDI\NDI 5 Tools\Runtime\Processing.NDI.Lib.x64.dll"),
            Path(r"C:\Program Files\NDI\NDI 6 Runtime\v6\Processing.NDI.Lib.x64.dll"),
            Path(r"C:\Program Files\NDI\NDI 5 Runtime\v5\Processing.NDI.Lib.x64.dll"),
        ]
    )
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


class NDIOutput:
    """Broadcast Program feed as an NDI source (compatible with OBS DistroAV / NDI plugin)."""

    FOURCC_BGRX = ord("B") | (ord("G") << 8) | (ord("R") << 16) | (ord("X") << 24)
    TIMECODE_SYNTHESIZE = 0x7FFFFFFFFFFFFFFF

    def __init__(self, stream_name: str = "Video Switcher (Program)") -> None:
        self.stream_name = stream_name
        self._lock = threading.Lock()
        self._lib = None
        self._sender: Optional[int] = None
        self._enabled = False
        self._last_error = ""
        self._resolved_name = ""
        self._bgra_bufs: list[Optional[np.ndarray]] = [None, None]
        self._buf_idx: int = 0
        self._has_async: bool = False

    @property
    def available(self) -> bool:
        return find_ndi_dll() is not None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._enabled and self._sender is not None

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def resolved_name(self) -> str:
        with self._lock:
            return self._resolved_name or self.stream_name

    def set_stream_name(self, new_name: str) -> bool:
        clean = new_name.strip() or "Video Switcher (Program)"
        if clean == self.stream_name:
            return True
        was_active = self.active
        if was_active:
            self.stop()
        self.stream_name = clean
        if was_active:
            return self.start()
        return True

    def get_connection_count(self) -> int:
        with self._lock:
            if not self._enabled or self._sender is None or self._lib is None:
                return 0
            try:
                return int(self._lib.NDIlib_send_get_no_connections(self._sender, 0))
            except Exception:
                return 0

    def start(self) -> bool:
        with self._lock:
            if self._sender is not None:
                self._enabled = True
                return True

            dll_path = find_ndi_dll()
            if not dll_path:
                self._last_error = "NDI Runtime DLL not found"
                return False

            try:
                lib = ctypes.CDLL(dll_path)
                lib.NDIlib_initialize.restype = c_bool
                lib.NDIlib_send_create.argtypes = [POINTER(_NDISendCreate)]
                lib.NDIlib_send_create.restype = c_void_p
                lib.NDIlib_send_send_video_v2.argtypes = [c_void_p, POINTER(_NDIVideoFrameV2)]
                self._has_async = hasattr(lib, "NDIlib_send_send_video_async_v2")
                if self._has_async:
                    lib.NDIlib_send_send_video_async_v2.argtypes = [c_void_p, POINTER(_NDIVideoFrameV2)]
                lib.NDIlib_send_destroy.argtypes = [c_void_p]
                lib.NDIlib_send_get_no_connections.argtypes = [c_void_p, c_uint32]
                lib.NDIlib_send_get_no_connections.restype = c_int
                lib.NDIlib_send_get_source_name.argtypes = [c_void_p]
                lib.NDIlib_send_get_source_name.restype = POINTER(_NDISource)

                if not lib.NDIlib_initialize():
                    self._last_error = "NDIlib_initialize() failed"
                    return False

                sender = None
                chosen_name = self.stream_name
                for suffix in ("", " #2", " #3", " #4"):
                    candidate = f"{self.stream_name}{suffix}"
                    create_cfg = _NDISendCreate(
                        p_ndi_name=candidate.encode("utf-8"),
                        p_groups=None,
                        clock_video=False,
                        clock_audio=False,
                    )
                    sender = lib.NDIlib_send_create(byref(create_cfg))
                    if sender:
                        chosen_name = candidate
                        break
                if not sender:
                    self._last_error = "NDIlib_send_create() returned NULL"
                    return False

                resolved = chosen_name
                try:
                    src_ptr = lib.NDIlib_send_get_source_name(sender)
                    if src_ptr and src_ptr.contents.p_ndi_name:
                        resolved = src_ptr.contents.p_ndi_name.decode("utf-8", "replace")
                except Exception:
                    pass

                self._lib = lib
                self._sender = sender
                self._resolved_name = resolved
                self._enabled = True
                self._last_error = ""
                return True
            except Exception as exc:
                self._last_error = str(exc)
                self._sender = None
                self._enabled = False
                return False

    def stop(self) -> None:
        with self._lock:
            self._enabled = False
            self._resolved_name = ""
            if self._sender is not None and self._lib is not None:
                try:
                    if self._has_async:
                        self._lib.NDIlib_send_send_video_async_v2(self._sender, None)
                    self._lib.NDIlib_send_destroy(self._sender)
                except Exception:
                    pass
            self._sender = None
            self._bgra_bufs = [None, None]
            self._buf_idx = 0

    def send_frame(self, frame_bgr: np.ndarray, fps: int = 30) -> None:
        with self._lock:
            if not self._enabled or self._sender is None or self._lib is None:
                return
            sender = self._sender
            lib = self._lib
            use_async = self._has_async

        h, w = frame_bgr.shape[:2]
        if use_async:
            buf = self._bgra_bufs[self._buf_idx]
            if buf is None or buf.shape[:2] != (h, w):
                # Flush any in-flight async buffer before reallocating on resolution change
                try:
                    lib.NDIlib_send_send_video_async_v2(sender, None)
                except Exception:
                    pass
                self._bgra_bufs[0] = np.empty((h, w, 4), dtype=np.uint8)
                self._bgra_bufs[1] = np.empty((h, w, 4), dtype=np.uint8)
                buf = self._bgra_bufs[self._buf_idx]
            self._buf_idx ^= 1
        else:
            if self._bgra_bufs[0] is None or self._bgra_bufs[0].shape[:2] != (h, w):
                self._bgra_bufs[0] = np.empty((h, w, 4), dtype=np.uint8)
            buf = self._bgra_bufs[0]

        bgra = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2BGRA, dst=buf)
        vf = _NDIVideoFrameV2(
            xres=w,
            yres=h,
            FourCC=self.FOURCC_BGRX,
            frame_rate_N=int(fps * 1000),
            frame_rate_D=1000,
            picture_aspect_ratio=float(w) / float(max(1, h)),
            frame_format_type=1,  # Progressive
            timecode=self.TIMECODE_SYNTHESIZE,
            p_data=bgra.ctypes.data,
            line_stride_in_bytes=w * 4,
            p_metadata=None,
            timestamp=0,
        )
        try:
            if use_async:
                lib.NDIlib_send_send_video_async_v2(sender, byref(vf))
            else:
                lib.NDIlib_send_send_video_v2(sender, byref(vf))
        except Exception as exc:
            self._last_error = str(exc)


def diagnose_ndi_environment(resolved_name: str = "", stream_name: str = "") -> dict:
    """Inspect NDI SDK runtime, Access Manager groups, local mDNS visibility, and Windows Firewall."""
    import json
    import subprocess
    import sys

    info = {
        "dll_path": find_ndi_dll() or "",
        "ndi_version": "",
        "send_group": "",
        "recv_group": "",
        "discovered_sources": [],
        "self_visible": False,
        "public_profiles": [],
        "ew_blocked": False,
        "ew_helper_allowed": None,
        "current_exe": sys.executable,
        "current_exe_allowed": None,
        "issues": [],
    }

    if info["dll_path"]:
        try:
            from ctypes import WinDLL, c_char_p

            lib = WinDLL(info["dll_path"])
            if hasattr(lib, "NDIlib_version"):
                lib.NDIlib_version.restype = c_char_p
                ver = lib.NDIlib_version()
                if ver:
                    info["ndi_version"] = ver.decode("utf-8", "replace")
        except Exception:
            pass
    else:
        info["issues"].append("Runtime NDI (Processing.NDI.Lib.x64.dll) tidak ditemukan.")

    cfg_path = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "NDI", "ndi-config.v1.json")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            groups = (cfg.get("ndi") or {}).get("groups") or {}
            info["send_group"] = str(groups.get("send", "")).strip(",")
            info["recv_group"] = str(groups.get("recv", "")).strip(",")
            if info["send_group"] and info["recv_group"] and info["send_group"].lower() != info["recv_group"].lower():
                info["issues"].append(
                    f"Grup NDI Access Manager tidak cocok: Send='{info['send_group']}' vs Recv='{info['recv_group']}' (sebaiknya 'Public')."
                )
        except Exception:
            pass

    try:
        from .devices import list_ndi_sources

        sources = list_ndi_sources(wait_ms=900)
        info["discovered_sources"] = [f"{s.name} ({s.url})" if s.url else s.name for s in sources]
        target_low = (resolved_name or stream_name or "").strip().lower()
        if target_low:
            info["self_visible"] = any(target_low in s.name.lower() for s in sources)
            if not info["self_visible"] and resolved_name:
                info["issues"].append(
                    f"Stream '{resolved_name}' belum muncul di NDI local discovery (cek mDNS UDP 5353 / Firewall)."
                )
    except Exception:
        pass

    try:
        ps_cmd = (
            "$ErrorActionPreference='SilentlyContinue';"
            "$pub = @(Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' } | Select-Object -ExpandProperty InterfaceAlias);"
            "$rules = Get-NetFirewallApplicationFilter | Where-Object { $_.Program -match 'EasyWorship|Video Switcher|\\.venv\\\\Scripts\\\\python' } | ForEach-Object {"
            "$r = Get-NetFirewallRule -AssociatedNetFirewallApplicationFilter $_;"
            "[PSCustomObject]@{Program=$_.Program;Action=$r.Action.ToString();Dir=$r.Direction.ToString();Enabled=$r.Enabled.ToString();Profile=$r.Profile.ToString()}"
            "};"
            "@{public_profiles=$pub;rules=@($rules)} | ConvertTo-Json -Compress -Depth 3"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout.strip():
            fw = json.loads(res.stdout.strip())
            pub = fw.get("public_profiles") or []
            if isinstance(pub, str):
                pub = [pub]
            info["public_profiles"] = pub
            rules = fw.get("rules") or []
            if isinstance(rules, dict):
                rules = [rules]

            exe_low = sys.executable.lower()
            cur_allowed = False
            ew_blocked = False
            ew_helper_allowed = False
            for r in rules:
                if str(r.get("Enabled", "")).lower() != "true":
                    continue
                if str(r.get("Dir", "")).lower() != "inbound":
                    continue
                prog = str(r.get("Program", "")).lower()
                act = str(r.get("Action", "")).lower()
                if "easyworship.exe" in prog and act == "block":
                    ew_blocked = True
                if "easyworshiphelper.exe" in prog and act == "allow":
                    ew_helper_allowed = True
                if exe_low == prog and act == "allow":
                    cur_allowed = True

            info["ew_blocked"] = ew_blocked
            info["ew_helper_allowed"] = ew_helper_allowed
            info["current_exe_allowed"] = cur_allowed

            if pub and ew_blocked:
                info["issues"].append(
                    "Windows Firewall MEMBLOKIR Inbound EasyWorship.exe (dan jaringan aktif berstatus Public). EasyWorship tidak akan menerima mDNS/NDI sampai diizinkan di Windows Firewall."
                )
            elif ew_blocked:
                info["issues"].append(
                    "Windows Firewall MEMBLOKIR Inbound EasyWorship.exe — izinkan EasyWorship 7 di Windows Defender Firewall."
                )
            if pub and not ew_helper_allowed:
                info["issues"].append(
                    "EasyWorshipHelper.exe belum punya aturan Allow Inbound di Windows Firewall pada jaringan Public."
                )
            if pub and not cur_allowed:
                info["issues"].append(
                    f"{os.path.basename(sys.executable)} belum punya aturan Allow Inbound di jaringan Public ({', '.join(pub)})."
                )
    except Exception:
        pass

    return info


class VirtualCamOutput:
    """Output Program feed to OBS Virtual Camera via pyvirtualcam."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cam = None
        self._width = 0
        self._height = 0
        self._fps = 30
        self._device_name = ""
        self._last_error = ""

    @property
    def active(self) -> bool:
        with self._lock:
            return self._cam is not None

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self, width: int, height: int, fps: int) -> bool:
        with self._lock:
            if self._cam is not None and (self._width, self._height, self._fps) == (width, height, fps):
                return True
            self._close_unlocked()
            try:
                import pyvirtualcam

                try:
                    cam = pyvirtualcam.Camera(
                        width=width,
                        height=height,
                        fps=fps,
                        fmt=pyvirtualcam.PixelFormat.BGR,
                        backend="obs",
                    )
                except Exception:
                    cam = pyvirtualcam.Camera(
                        width=width,
                        height=height,
                        fps=fps,
                        fmt=pyvirtualcam.PixelFormat.BGR,
                    )
                self._cam = cam
                self._width = width
                self._height = height
                self._fps = fps
                self._device_name = getattr(cam, "device", "Virtual Camera")
                self._last_error = ""
                return True
            except Exception as exc:
                self._last_error = str(exc)
                self._cam = None
                return False

    def _close_unlocked(self) -> None:
        if self._cam is not None:
            try:
                self._cam.close()
            except Exception:
                pass
            self._cam = None
            self._device_name = ""

    def stop(self) -> None:
        with self._lock:
            self._close_unlocked()

    def send_frame(self, frame_bgr: np.ndarray) -> None:
        with self._lock:
            cam = self._cam
            if cam is None:
                return
            h, w = frame_bgr.shape[:2]
            if w != self._width or h != self._height:
                frame_bgr = cv2.resize(frame_bgr, (self._width, self._height), interpolation=cv2.INTER_LINEAR)
            try:
                cam.send(np.ascontiguousarray(frame_bgr))
            except Exception as exc:
                self._last_error = str(exc)
