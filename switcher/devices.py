"""Device discovery for Windows displays (via mss) and DirectShow cameras (Iriun, Camo, USB, etc.)."""

from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
import sys
import threading
from ctypes import POINTER, Structure, byref, c_bool, c_char_p, c_uint32, c_void_p, wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import mss


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    name: str
    width: int
    height: int
    left: int
    top: int
    is_primary: bool

    @property
    def label(self) -> str:
        if self.index == 0:
            return f"All Displays ({self.width}x{self.height})"
        primary_tag = " [Primary]" if self.is_primary else ""
        return f"Display {self.index}: {self.width}x{self.height}{primary_tag}"


@dataclass(frozen=True)
class CameraInfo:
    name: str
    alt_name: str = ""
    is_virtual_obs: bool = False
    dshow_index: Optional[int] = None
    display_suffix: str = ""

    @property
    def label(self) -> str:
        base = f"{self.name} {self.display_suffix}".strip() if self.display_suffix else self.name
        if self.is_virtual_obs:
            return f"{base} [OBS Loopback]"
        return base


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    process_name: str = ""
    width: int = 0
    height: int = 0

    @property
    def label(self) -> str:
        proc = f"[{self.process_name}] " if self.process_name else ""
        short_title = self.title if len(self.title) <= 44 else (self.title[:41] + "...")
        return f"{proc}{short_title}"


@dataclass(frozen=True)
class NDISourceInfo:
    name: str
    url: str = ""
    is_self_loopback: bool = False

    @property
    def label(self) -> str:
        if self.is_self_loopback:
            return f"{self.name} [Self Loopback]"
        return self.name


def list_monitors() -> List[MonitorInfo]:
    """Return available monitors using mss."""
    results: List[MonitorInfo] = []
    with mss.MSS() as sct:
        monitors = sct.monitors
        # monitors[0] is the bounding box of all monitors combined
        for idx in range(1, len(monitors)):
            m = monitors[idx]
            results.append(
                MonitorInfo(
                    index=idx,
                    name=m.get("name", f"Display {idx}"),
                    width=int(m["width"]),
                    height=int(m["height"]),
                    left=int(m["left"]),
                    top=int(m["top"]),
                    is_primary=bool(m.get("is_primary", idx == 1)),
                )
            )
        if len(monitors) > 2:
            m0 = monitors[0]
            results.append(
                MonitorInfo(
                    index=0,
                    name="All Displays",
                    width=int(m0["width"]),
                    height=int(m0["height"]),
                    left=int(m0["left"]),
                    top=int(m0["top"]),
                    is_primary=False,
                )
            )
    return results


def _probe_dshow_via_pyav(target: str, option_key: str) -> str:
    """Query FFmpeg DirectShow info directly via PyAV without spawning ffmpeg.exe."""
    try:
        import av

        prev_level = av.logging.get_level()
        av.logging.set_level(av.logging.INFO)
        try:
            with av.logging.Capture(local=False) as logs:
                try:
                    av.open(target, format="dshow", options={option_key: "true"})
                except Exception:
                    pass
            return "".join(msg for _lvl, _ctx, msg in logs)
        finally:
            av.logging.set_level(prev_level)
    except Exception:
        return ""


def _normalize_dshow_alt(path: str) -> str:
    p = path.strip()
    if not p:
        return ""
    if p.startswith("@"):
        return p
    if p.startswith("\\\\?\\"):
        return f"@device_pnp_{p}"
    return p


def _list_dshow_com_cameras() -> List[CameraInfo]:
    """Enumerate Windows CLSID_VideoInputDeviceCategory via DirectShow COM ICreateDevEnum."""
    if sys.platform != "win32":
        return []
    found: List[CameraInfo] = []
    did_coinit = False
    try:
        import comtypes
        import comtypes.automation
        from comtypes import COMMETHOD, GUID, IUnknown
        from ctypes import HRESULT

        class _IPropertyBag(IUnknown):
            _iid_ = GUID("{55272A00-42CB-11CE-8135-00AA004BB851}")
            _methods_ = [
                COMMETHOD(
                    [],
                    HRESULT,
                    "Read",
                    (["in"], ctypes.c_wchar_p, "pszPropName"),
                    (["in", "out"], POINTER(comtypes.automation.VARIANT), "pVar"),
                    (["in"], c_void_p, "pErrorLog"),
                ),
                COMMETHOD([], HRESULT, "Write"),
            ]

        class _IMoniker(IUnknown):
            _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")
            _methods_ = [
                COMMETHOD([], HRESULT, "GetClassID"),
                COMMETHOD([], HRESULT, "IsDirty"),
                COMMETHOD([], HRESULT, "Load"),
                COMMETHOD([], HRESULT, "Save"),
                COMMETHOD([], HRESULT, "GetSizeMax"),
                COMMETHOD([], HRESULT, "BindToObject"),
                COMMETHOD(
                    [],
                    HRESULT,
                    "BindToStorage",
                    (["in"], c_void_p, "pbc"),
                    (["in"], c_void_p, "pmkToLeft"),
                    (["in"], POINTER(GUID), "riid"),
                    (["out"], POINTER(POINTER(IUnknown)), "ppvObj"),
                ),
            ]

        class _IEnumMoniker(IUnknown):
            _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")
            _methods_ = [
                COMMETHOD(
                    [],
                    HRESULT,
                    "Next",
                    (["in"], c_uint32, "celt"),
                    (["out"], POINTER(POINTER(_IMoniker)), "rgelt"),
                    (["out"], POINTER(c_uint32), "pceltFetched"),
                ),
            ]

        class _ICreateDevEnum(IUnknown):
            _iid_ = GUID("{29840822-5B84-11D0-BD3B-00A0C911CE86}")
            _methods_ = [
                COMMETHOD(
                    [],
                    HRESULT,
                    "CreateClassEnumerator",
                    (["in"], POINTER(GUID), "clsidDeviceClass"),
                    (["out"], POINTER(POINTER(_IEnumMoniker)), "ppEnumMoniker"),
                    (["in"], c_uint32, "dwFlags"),
                ),
            ]

        try:
            comtypes.CoInitialize()
            did_coinit = True
        except Exception:
            pass

        dev_enum = comtypes.CoCreateInstance(GUID("{62BE5D10-60EB-11D0-BD3B-00A0C911CE86}"), interface=_ICreateDevEnum)
        enum_mon = dev_enum.CreateClassEnumerator(byref(GUID("{860BB310-5D01-11D0-BD3B-00A0C911CE86}")), 0)
        idx = 0
        while enum_mon:
            mon, fetched = enum_mon.Next(1)
            if not fetched or not mon:
                break
            try:
                unk = mon.BindToStorage(None, None, byref(_IPropertyBag._iid_))
                pb = unk.QueryInterface(_IPropertyBag)
                friendly = str(pb.Read("FriendlyName", comtypes.automation.VARIANT(), None) or "").strip()
                alt_raw = ""
                try:
                    alt_raw = str(pb.Read("DevicePath", comtypes.automation.VARIANT(), None) or "").strip()
                except Exception:
                    pass
                if friendly:
                    found.append(
                        CameraInfo(
                            name=friendly,
                            alt_name=_normalize_dshow_alt(alt_raw),
                            is_virtual_obs=("obs virtual camera" in friendly.lower()),
                            dshow_index=idx,
                        )
                    )
            except Exception:
                pass
            idx += 1
    except Exception:
        pass
    finally:
        if did_coinit:
            try:
                import comtypes

                comtypes.CoUninitialize()
            except Exception:
                pass
    return found


def _list_windows_video_cameras() -> List[CameraInfo]:
    """Read Windows video camera/capture interfaces (catches WUDF Iriun #1-#4 and USB video capture cards)."""
    if sys.platform != "win32":
        return []
    found: List[CameraInfo] = []
    seen_alts: set[str] = set()
    try:
        import winreg

        # KSCATEGORY_VIDEO_CAMERA + KSCATEGORY_VIDEO (video-only capture filters, excludes audio-only)
        guids = (
            "{e5323777-f976-4f5b-9b55-b94699c46e44}",
            "{6994ad05-93ef-11d0-a3cc-00a0c9223196}",
        )
        for guid in guids:
            base = rf"SYSTEM\CurrentControlSet\Control\DeviceClasses\{guid}"
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root_key:
                    sub_count = winreg.QueryInfoKey(root_key)[0]
                    for i in range(sub_count):
                        sub_name = winreg.EnumKey(root_key, i)
                        if sub_name == "Properties":
                            continue
                        try:
                            with winreg.OpenKey(root_key, sub_name) as dev_key:
                                inst_count = winreg.QueryInfoKey(dev_key)[0]
                                for j in range(inst_count):
                                    inst_name = winreg.EnumKey(dev_key, j)
                                    if not inst_name.startswith("#"):
                                        continue
                                    # If Control\Linked exists and is 0, device is currently disconnected
                                    try:
                                        with winreg.OpenKey(dev_key, f"{inst_name}\\Control") as ctrl_key:
                                            linked = winreg.QueryValueEx(ctrl_key, "Linked")[0]
                                            if int(linked) == 0:
                                                continue
                                    except FileNotFoundError:
                                        pass

                                    try:
                                        with winreg.OpenKey(dev_key, f"{inst_name}\\Device Parameters") as param_key:
                                            friendly = str(winreg.QueryValueEx(param_key, "FriendlyName")[0]).strip()
                                    except OSError:
                                        continue

                                    if friendly:
                                        alt_norm = _normalize_dshow_alt(sub_name.replace("##?#", "\\\\?\\"))
                                        dedup = f"{friendly.lower()}|{alt_norm.lower()}"
                                        if dedup in seen_alts:
                                            continue
                                        seen_alts.add(dedup)
                                        found.append(
                                            CameraInfo(
                                                name=friendly,
                                                alt_name=alt_norm,
                                                is_virtual_obs=("obs virtual camera" in friendly.lower()),
                                            )
                                        )
                        except OSError:
                            continue
            except OSError:
                continue
    except OSError:
        pass
    return found


def _camera_sort_key(cam: CameraInfo) -> tuple:
    low = cam.name.lower()
    # Keep Iriun Webcam 1..4 grouped cleanly in numeric order near the top
    m = re.match(r"^iriun webcam(?:\s*#?(\d+))?$", low)
    if m:
        num = int(m.group(1)) if m.group(1) else 1
        return (False, 0, num, low)
    return (cam.is_virtual_obs, 1, 0, low)


_RES_CACHE: Dict[str, List[str]] = {}
DEFAULT_CAMERA_RESOLUTIONS = [
    "1920x1080",
    "1280x720",
    "960x540",
    "640x480",
    "640x360",
]


def list_camera_resolutions(device_name: str, cached_only: bool = False) -> List[str]:
    """Query supported capture resolutions (WxH) for a DirectShow camera via PyAV."""
    key = device_name.strip().lower()
    if not key:
        return list(DEFAULT_CAMERA_RESOLUTIONS)
    if key in _RES_CACHE:
        return list(_RES_CACHE[key])
    if cached_only:
        return list(DEFAULT_CAMERA_RESOLUTIONS)

    found_sizes: set[tuple[int, int]] = set()
    output = _probe_dshow_via_pyav(f"video={device_name}", "list_options")
    for m in re.finditer(r"min s=(\d+)x(\d+)", output):
        w, h = int(m.group(1)), int(m.group(2))
        if w >= 160 and h >= 120:
            found_sizes.add((w, h))

    if found_sizes:
        ordered = [
            f"{w}x{h}"
            for w, h in sorted(found_sizes, key=lambda s: (s[0] * s[1], s[0]), reverse=True)
        ]
    else:
        ordered = list(DEFAULT_CAMERA_RESOLUTIONS)

    _RES_CACHE[key] = ordered
    return list(ordered)


def _cam_merge_key(cam: CameraInfo) -> str:
    alt = cam.alt_name.strip().lower()
    if alt:
        # Compare device root path ignoring trailing KS category GUID differences
        m = re.search(r"\\\\\?\\([^#]+#[^#]+#[^#]+)", alt)
        if m:
            return f"{cam.name.lower()}|{m.group(1)}"
        return f"{cam.name.lower()}|{alt}"
    return cam.name.lower()


def list_cameras(fast: bool = False) -> List[CameraInfo]:
    """Enumerate video capture devices (DirectShow COM + PyAV + Windows Video Registry, incl. USB Capture & Iriun #1-#4)."""
    merged: Dict[str, CameraInfo] = {}
    name_to_key: Dict[str, str] = {}

    def _upsert(cam: CameraInfo) -> None:
        key = _cam_merge_key(cam)
        low_name = cam.name.lower()
        if key not in merged and low_name in name_to_key:
            existing_key = name_to_key[low_name]
            if (not cam.alt_name) or (not merged[existing_key].alt_name):
                key = existing_key
        prev = merged.get(key)
        if prev is None:
            merged[key] = cam
            name_to_key.setdefault(low_name, key)
        else:
            updated = CameraInfo(
                name=prev.name,
                alt_name=prev.alt_name or cam.alt_name,
                is_virtual_obs=prev.is_virtual_obs or cam.is_virtual_obs,
                dshow_index=prev.dshow_index if prev.dshow_index is not None else cam.dshow_index,
                display_suffix=prev.display_suffix or cam.display_suffix,
            )
            new_key = _cam_merge_key(updated)
            if new_key != key:
                merged.pop(key, None)
                merged[new_key] = updated
                if name_to_key.get(low_name) == key:
                    name_to_key[low_name] = new_key
            else:
                merged[key] = updated

    if not fast:
        for cam in _list_dshow_com_cameras():
            _upsert(cam)

        output = _probe_dshow_via_pyav("dummy", "list_devices")
        if output:
            dev_pattern = re.compile(r'"(.+?)"\s*\((video|audio|none)\)')
            alt_pattern = re.compile(r'Alternative name\s+"(.+?)"')

            pending_camera: CameraInfo | None = None
            for raw_line in output.splitlines():
                line = raw_line.strip()
                m_dev = dev_pattern.search(line)
                if m_dev:
                    if pending_camera is not None:
                        _upsert(pending_camera)
                        pending_camera = None
                    name, kind = m_dev.group(1), m_dev.group(2)
                    if kind == "video":
                        pending_camera = CameraInfo(
                            name=name,
                            is_virtual_obs=("obs virtual camera" in name.lower()),
                        )
                    continue

                m_alt = alt_pattern.search(line)
                if m_alt and pending_camera is not None:
                    _upsert(
                        CameraInfo(
                            name=pending_camera.name,
                            alt_name=_normalize_dshow_alt(m_alt.group(1)),
                            is_virtual_obs=pending_camera.is_virtual_obs,
                        )
                    )
                    pending_camera = None

            if pending_camera is not None:
                _upsert(pending_camera)

    for cam in _list_windows_video_cameras():
        _upsert(cam)

    cameras = list(merged.values())
    cameras.sort(key=_camera_sort_key)

    # Disambiguate duplicate hardware friendly names (e.g., two "USB Video" capture dongles)
    counts: Dict[str, int] = {}
    disambiguated: List[CameraInfo] = []
    for cam in cameras:
        low = cam.name.lower()
        n = counts.get(low, 0) + 1
        counts[low] = n
        if n > 1 and not cam.display_suffix:
            disambiguated.append(
                CameraInfo(
                    name=cam.name,
                    alt_name=cam.alt_name,
                    is_virtual_obs=cam.is_virtual_obs,
                    dshow_index=cam.dshow_index,
                    display_suffix=f"#{n}",
                )
            )
        else:
            disambiguated.append(cam)
    return disambiguated


def _get_process_name(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    try:
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            POINTER(wintypes.DWORD),
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            if k32.QueryFullProcessImageNameW(handle, 0, buf, byref(size)):
                return Path(buf.value).name
        finally:
            k32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def list_windows(exclude_hwnds: Optional[set[int]] = None) -> List[WindowInfo]:
    """Enumerate visible top-level application windows on Windows for Specific Window Capture."""
    if sys.platform != "win32":
        return []

    excluded_titles = {
        "program manager",
        "windows input experience",
        "microsoft text input application",
        "settings",
    }
    excluded_hwnds = exclude_hwnds or set()
    user32 = ctypes.windll.user32
    try:
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        dwmapi = None

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    DWMWA_CLOAKED = 14

    results: List[WindowInfo] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if int(hwnd) in excluded_hwnds:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex_style & WS_EX_TOOLWINDOW:
            return True

        # Skip UWP cloaked (hidden background) windows
        if dwmapi is not None:
            cloaked = wintypes.DWORD(0)
            if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                if cloaked.value != 0:
                    return True

        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title.lower() in excluded_titles:
            return True
        if title.startswith("Video Switcher Studio") or title.startswith("Video Switcher - Program Output"):
            return True

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, byref(rect)):
            return True
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        # Allow minimized windows (GetWindowRect gives offscreen coords, size ~160x28) or normal >= 100x80
        is_iconic = bool(user32.IsIconic(hwnd))
        if not is_iconic and (w < 100 or h < 80):
            return True

        proc_name = _get_process_name(hwnd)
        results.append(WindowInfo(hwnd=int(hwnd), title=title, process_name=proc_name, width=w, height=h))
        return True

    user32.EnumWindows(EnumWindowsProc(_callback), 0)
    results.sort(key=lambda win: (win.process_name.lower(), win.title.lower()))
    return results


class _NDISourceStruct(Structure):
    _fields_ = [("p_ndi_name", c_char_p), ("p_url_address", c_char_p)]


_NDI_FINDER_LOCK = threading.Lock()
_NDI_LIB = None
_NDI_FINDER: Optional[int] = None


def _get_ndi_finder():
    global _NDI_LIB, _NDI_FINDER
    with _NDI_FINDER_LOCK:
        if _NDI_FINDER is not None and _NDI_LIB is not None:
            return _NDI_LIB, _NDI_FINDER

        from .outputs import find_ndi_dll

        dll_path = find_ndi_dll()
        if not dll_path:
            return None, None
        try:
            lib = ctypes.CDLL(dll_path)
            lib.NDIlib_initialize.restype = c_bool
            lib.NDIlib_find_create_v2.argtypes = [c_void_p]
            lib.NDIlib_find_create_v2.restype = c_void_p
            lib.NDIlib_find_wait_for_sources.argtypes = [c_void_p, c_uint32]
            lib.NDIlib_find_wait_for_sources.restype = c_bool
            lib.NDIlib_find_get_current_sources.argtypes = [c_void_p, POINTER(c_uint32)]
            lib.NDIlib_find_get_current_sources.restype = POINTER(_NDISourceStruct)

            if not lib.NDIlib_initialize():
                return None, None
            finder = lib.NDIlib_find_create_v2(None)
            if not finder:
                return None, None
            _NDI_LIB = lib
            _NDI_FINDER = finder
            return lib, finder
        except Exception:
            return None, None


def list_ndi_sources(wait_ms: int = 350) -> List[NDISourceInfo]:
    """Discover NDI streams on the local machine / LAN using NDI SDK Runtime."""
    lib, finder = _get_ndi_finder()
    if lib is None or finder is None:
        return []

    try:
        if wait_ms > 0:
            lib.NDIlib_find_wait_for_sources(finder, int(wait_ms))
        cnt = c_uint32(0)
        srcs = lib.NDIlib_find_get_current_sources(finder, byref(cnt))
        found: List[NDISourceInfo] = []
        for i in range(cnt.value):
            raw_name = srcs[i].p_ndi_name
            raw_url = srcs[i].p_url_address
            name = raw_name.decode("utf-8", "replace") if raw_name else ""
            url = raw_url.decode("utf-8", "replace") if raw_url else ""
            if not name:
                continue
            low = name.lower()
            is_self = (
                ("video switcher (program)" in low)
                or ("video switcher (preview)" in low)
                or ("video switcher program" in low)
                or ("video switcher preview" in low)
            )
            found.append(NDISourceInfo(name=name, url=url, is_self_loopback=is_self))
        found.sort(key=lambda s: (s.is_self_loopback, s.name.lower()))
        return found
    except Exception:
        return []
