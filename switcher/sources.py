"""Live video input sources: Display Capture, DirectShow Cameras (Iriun, Camo, USB), Test Patterns, Images."""

from __future__ import annotations

import base64
import ctypes
import sys
import threading
import time
import zlib
from ctypes import (
    POINTER,
    Structure,
    byref,
    c_bool,
    c_char_p,
    c_float,
    c_int,
    c_int64,
    c_uint8,
    c_uint16,
    c_uint32,
    c_void_p,
    cast,
    sizeof,
    wintypes,
)
from pathlib import Path
from typing import Optional, Tuple

import av
import cv2
import mss
import numpy as np


def fit_frame_to_canvas(
    frame: np.ndarray,
    target_w: int,
    target_h: int,
    mode: str = "contain",
) -> np.ndarray:
    """Resize/pad/crop a BGR frame cleanly to (target_h, target_w, 3) uint8."""
    if frame is None or frame.size == 0:
        return np.zeros((target_h, target_w, 3), dtype=np.uint8)

    h, w = frame.shape[:2]
    if w == target_w and h == target_h:
        return np.ascontiguousarray(frame)

    if mode == "stretch":
        resized = cv2.resize(frame, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        return np.ascontiguousarray(resized)

    if mode == "cover":
        scale = max(target_w / w, target_h / h)
        nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        x0 = max(0, (nw - target_w) // 2)
        y0 = max(0, (nh - target_h) // 2)
        cropped = resized[y0 : y0 + target_h, x0 : x0 + target_w]
        if cropped.shape[0] != target_h or cropped.shape[1] != target_w:
            cropped = cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        return np.ascontiguousarray(cropped)

    # Default: "contain" (letterbox / pillarbox preserving aspect ratio)
    scale = min(target_w / w, target_h / h)
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
    if nw == target_w and nh == target_h:
        return np.ascontiguousarray(resized)
    canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    x0 = (target_w - nw) // 2
    y0 = (target_h - nh) // 2
    canvas[y0 : y0 + nh, x0 : x0 + nw] = resized
    return canvas


def make_slate(
    width: int,
    height: int,
    title: str,
    subtitle: str = "",
    accent_bgr: Tuple[int, int, int] = (230, 145, 56),
) -> np.ndarray:
    """Create a clean broadcast standby/no-signal frame."""
    img = np.full((height, width, 3), (20, 22, 28), dtype=np.uint8)

    # Subtle diagonal grid lines
    step = max(32, width // 24)
    for x in range(0, width, step):
        cv2.line(img, (x, 0), (x, height), (28, 31, 39), 1)
    for y in range(0, height, step):
        cv2.line(img, (0, y), (width, y), (28, 31, 39), 1)

    # Accent top/bottom bars
    cv2.rectangle(img, (0, 0), (width, 6), accent_bgr, -1)
    cv2.rectangle(img, (0, height - 6), (width, height), accent_bgr, -1)

    scale = max(0.55, width / 1280.0)
    font = cv2.FONT_HERSHEY_SIMPLEX

    (tw, th), _ = cv2.getTextSize(title, font, 1.15 * scale, max(2, int(2 * scale)))
    tx = max(20, (width - tw) // 2)
    ty = height // 2 - int(10 * scale)
    cv2.putText(img, title, (tx, ty), font, 1.15 * scale, (240, 244, 250), max(2, int(2 * scale)), cv2.LINE_AA)

    if subtitle:
        (sw, sh), _ = cv2.getTextSize(subtitle, font, 0.68 * scale, 1)
        sx = max(20, (width - sw) // 2)
        sy = ty + int(46 * scale)
        cv2.putText(img, subtitle, (sx, sy), font, 0.68 * scale, (165, 175, 195), 1, cv2.LINE_AA)

    return img


_PLAIN_TEXT_CACHE: dict[tuple[int, int, str], np.ndarray] = {}


def make_plain_text_frame(width: int, height: int, text: str = "No Input Detected") -> np.ndarray:
    """Create a plain solid black frame containing only centered text with zero logos or bars."""
    key = (int(width), int(height), text)
    cached = _PLAIN_TEXT_CACHE.get(key)
    if cached is not None:
        return cached

    img = np.zeros((height, width, 3), dtype=np.uint8)
    scale = max(0.6, width / 1280.0)
    font = cv2.FONT_HERSHEY_SIMPLEX
    thickness = max(1, int(round(2.0 * scale)))
    (tw, th), _ = cv2.getTextSize(text, font, 1.0 * scale, thickness)
    tx = max(16, (width - tw) // 2)
    ty = (height + th) // 2
    cv2.putText(img, text, (tx, ty), font, 1.0 * scale, (230, 235, 242), thickness, cv2.LINE_AA)
    _PLAIN_TEXT_CACHE[key] = img
    return img


# Exact 13x138 white-text bitmask for Iriun Webcam's centered "Looking for the phone" standby banner
_IRIUN_TEXT_B64 = (
    "eNo9TkEKwjAQnBLwFOjVXvKGlgVPEr8SKOwbBD3UXzQgfsIPVISeFu/eWvoBHyBomliHYWcZhmE64NYAXaQGUAY6wEGFTyGas78GB"
    "DGlsnHaHG2+3R/GwVpjTSfy9P7kz1okUORFtGV2zIp2igLeWh6FbwvfiGBO3IPdM6/YEWFOlEtJu5R8Loa4Huo+uxo1VVM1AGkI0p"
    "AfOEn5N/IkOt4vcHlBAQ=="
)
_IRIUN_TEXT_MASK: Optional[np.ndarray] = None


def _get_iriun_text_mask() -> np.ndarray:
    global _IRIUN_TEXT_MASK
    if _IRIUN_TEXT_MASK is None:
        raw = zlib.decompress(base64.b64decode(_IRIUN_TEXT_B64))
        _IRIUN_TEXT_MASK = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[: 13 * 138].reshape((13, 138)).astype(bool)
    return _IRIUN_TEXT_MASK


def _is_iriun_standby_frame(bgr: np.ndarray) -> bool:
    """Detect Iriun Webcam's 'Looking for the phone' sleeping-cat standby screen across any resolution."""
    if bgr is None or bgr.ndim != 3:
        return False
    h, w = bgr.shape[:2]
    if h < 240 or w < 320:
        return False
    # Standby background is solid black outside the small centered sprite + text
    if (
        int(bgr[8, 8].max()) > 12
        or int(bgr[8, w - 9].max()) > 12
        or int(bgr[h - 9, 8].max()) > 12
        or int(bgr[h - 9, w - 9].max()) > 12
    ):
        return False
    cy, cx = h // 2, w // 2
    y0, y1 = cy + 3, cy + 16
    x0, x1 = cx - 69, cx + 69
    if y0 < 0 or y1 > h or x0 < 0 or x1 > w:
        return False
    crop = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY) > 128
    mask = _get_iriun_text_mask()
    inter = int((crop & mask).sum())
    if inter == 0:
        return False
    union = int((crop | mask).sum())
    return (inter / float(union)) >= 0.85


class VideoSource:
    """Thread-safe base class for live video inputs."""

    def __init__(
        self,
        source_id: str,
        label: str,
        kind: str,
        width: int = 1280,
        height: int = 720,
        target_fps: int = 30,
        fit_mode: str = "contain",
    ) -> None:
        self.source_id = source_id
        self.label = label
        self.kind = kind
        self._target_w = width
        self._target_h = height
        self._target_fps = max(5, target_fps)
        self._fit_mode = fit_mode

        self._lock = threading.Lock()
        self._frame: np.ndarray = make_slate(width, height, label, "Initializing...")
        self._frame_seq: int = 1
        self._status: str = "INIT"
        self._measured_fps: float = 0.0
        self._priority: bool = True

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_priority(self, priority: bool) -> None:
        self._priority = priority

    def is_priority(self) -> bool:
        return self._priority

    def get_frame_seq(self) -> int:
        with self._lock:
            return self._frame_seq

    def set_target_size(self, width: int, height: int) -> None:
        with self._lock:
            self._target_w = width
            self._target_h = height

    def set_target_fps(self, fps: int) -> None:
        self._target_fps = max(5, fps)

    def set_fit_mode(self, mode: str) -> None:
        self._fit_mode = mode

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name=f"Source-{self.source_id}", daemon=True)
        self._thread.start()

    def stop(self, wait: bool = True) -> None:
        self._stop_event.set()
        t = self._thread
        if wait and t is not None and t.is_alive():
            t.join(timeout=2.0)
        if wait or (t is not None and not t.is_alive()):
            self._thread = None

    def _update_frame(self, frame: np.ndarray, status: str, fps: float) -> None:
        with self._lock:
            self._frame = frame
            self._frame_seq += 1
            self._status = status
            self._measured_fps = fps

    def get_frame(self) -> np.ndarray:
        with self._lock:
            tw, th = self._target_w, self._target_h
            frame = self._frame
        if frame.shape[1] != tw or frame.shape[0] != th:
            return fit_frame_to_canvas(frame, tw, th, "contain")
        return frame

    def get_status(self) -> Tuple[str, float]:
        with self._lock:
            return self._status, self._measured_fps

    def _run(self) -> None:
        raise NotImplementedError


class DisplaySource(VideoSource):
    """High-speed Windows Display Capture using DXGI Desktop Duplication (dxcam) with mss fallback."""

    def __init__(
        self,
        source_id: str,
        monitor_index: int = 1,
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        target_fps: int = 30,
        fit_mode: str = "contain",
        use_hw_accel: bool = True,
    ) -> None:
        super().__init__(
            source_id=source_id,
            label=label or f"Display {monitor_index}",
            kind="display",
            width=width,
            height=height,
            target_fps=target_fps,
            fit_mode=fit_mode,
        )
        self.monitor_index = monitor_index
        self.use_hw_accel = use_hw_accel
        self.backend_used = "GDI"

    def _run(self) -> None:
        # Try DXGI Desktop Duplication for single monitors (output_idx >= 0)
        if self.use_hw_accel and sys.platform == "win32" and self.monitor_index >= 1:
            if self._run_dxgi():
                return
        self._run_mss()

    def _run_dxgi(self) -> bool:
        try:
            import dxcam
        except Exception:
            return False

        cam = None
        try:
            out_idx = max(0, self.monitor_index - 1)
            try:
                cam = dxcam.create(output_idx=out_idx, output_color="BGR")
            except Exception:
                cam = None
            # NVIDIA Optimus / multi-GPU fallback: probe device_idx 0..2
            if cam is None:
                for dev_idx in range(3):
                    try:
                        cam = dxcam.create(device_idx=dev_idx, output_idx=out_idx, output_color="BGR")
                        if cam is not None:
                            break
                    except Exception:
                        cam = None
            if cam is None:
                return False
            self.backend_used = "DXGI"
        except Exception:
            return False

        fps_count = 0
        fps_timer = time.perf_counter()
        measured_fps = 0.0
        last_bgr: Optional[np.ndarray] = None
        last_target_size: Tuple[int, int] = (0, 0)
        consec_none = 0

        try:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                try:
                    frame = cam.grab()
                    tw, th = self._target_w, self._target_h
                    if frame is not None:
                        consec_none = 0
                        last_bgr = frame
                        last_target_size = (tw, th)
                        fitted = fit_frame_to_canvas(frame, tw, th, self._fit_mode)
                        fps_count += 1
                        now = time.perf_counter()
                        if now - fps_timer >= 1.0:
                            measured_fps = fps_count / (now - fps_timer)
                            fps_count = 0
                            fps_timer = now
                        self._update_frame(fitted, "LIVE", measured_fps)
                    else:
                        consec_none += 1
                        if last_bgr is not None:
                            if (tw, th) != last_target_size:
                                last_target_size = (tw, th)
                                self._update_frame(fit_frame_to_canvas(last_bgr, tw, th, self._fit_mode), "LIVE", measured_fps)
                            else:
                                now = time.perf_counter()
                                if now - fps_timer >= 1.0:
                                    measured_fps = float(self._target_fps if self._priority else 8)
                                    fps_timer = now
                                    with self._lock:
                                        self._status = "LIVE"
                                        self._measured_fps = measured_fps
                        elif consec_none > 15:
                            # Desktop may be protected/locked or waiting for first frame
                            return False
                except Exception:
                    return False

                interval = (1.0 / max(5, self._target_fps)) if self._priority else 0.125
                elapsed = time.perf_counter() - t0
                if elapsed < interval:
                    self._stop_event.wait(interval - elapsed)
            return True
        finally:
            try:
                cam.release()
            except Exception:
                pass
            del cam
            import gc

            gc.collect()

    def _run_mss(self) -> None:
        self.backend_used = "MSS"
        fps_count = 0
        fps_timer = time.perf_counter()
        measured_fps = 0.0

        with mss.MSS() as sct:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                try:
                    monitors = sct.monitors
                    idx = self.monitor_index if self.monitor_index < len(monitors) else 1
                    mon = monitors[idx]
                    raw = sct.grab(mon)
                    # raw is BGRA; drop alpha channel without copy where possible
                    bgra = np.asarray(raw, dtype=np.uint8)
                    bgr = bgra[:, :, :3]
                    tw, th = self._target_w, self._target_h
                    fitted = fit_frame_to_canvas(bgr, tw, th, self._fit_mode)

                    fps_count += 1
                    now = time.perf_counter()
                    if now - fps_timer >= 1.0:
                        measured_fps = fps_count / (now - fps_timer)
                        fps_count = 0
                        fps_timer = now

                    self._update_frame(fitted, "LIVE", measured_fps)
                except Exception as exc:
                    tw, th = self._target_w, self._target_h
                    msg = str(exc)
                    if "BitBlt" in msg or "screen grab" in msg.lower():
                        slate = make_slate(
                            tw,
                            th,
                            self.label,
                            "Desktop locked / protected (waiting for interactive desktop)",
                            (220, 165, 45),
                        )
                        self._update_frame(slate, "PROTECTED", 0.0)
                    else:
                        slate = make_slate(tw, th, self.label, f"Capture error: {msg[:60]}", (60, 70, 220))
                        self._update_frame(slate, "ERROR", 0.0)
                    time.sleep(0.5)

                interval = (1.0 / max(5, self._target_fps)) if self._priority else 0.125
                elapsed = time.perf_counter() - t0
                if elapsed < interval:
                    self._stop_event.wait(interval - elapsed)


class CameraSource(VideoSource):
    """DirectShow / OpenCV video source (Iriun Webcam, Camo, NDI Webcam, USB Capture/Cameras)."""

    def __init__(
        self,
        source_id: str,
        device_name: str,
        alt_name: str = "",
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        target_fps: int = 30,
        fit_mode: str = "contain",
        mirror: bool = False,
        capture_resolution: str = "",
        dshow_index: Optional[int] = None,
    ) -> None:
        super().__init__(
            source_id=source_id,
            label=label or device_name,
            kind="camera",
            width=width,
            height=height,
            target_fps=target_fps,
            fit_mode=fit_mode,
        )
        self.device_name = device_name
        self.alt_name = alt_name
        self.mirror = mirror
        self.capture_resolution = capture_resolution.strip()
        self.dshow_index = dshow_index
        self._is_iriun = "iriun" in device_name.lower()
        self._in_standby = False
        self._last_standby_size: Tuple[int, int] = (0, 0)
        self._input_size: Tuple[int, int] = (0, 0)

    def get_input_size(self) -> Tuple[int, int]:
        with self._lock:
            return self._input_size

    def _open_container(self) -> av.container.InputContainer:
        targets: list[str] = []
        if self.alt_name and self.alt_name.startswith("@device_"):
            targets.append(f"video={self.alt_name}")
        targets.append(f"video={self.device_name}")
        if self.alt_name and f"video={self.alt_name}" not in targets:
            targets.append(f"video={self.alt_name}")

        option_candidates = []
        if self.capture_resolution:
            option_candidates.extend(
                [
                    {"video_size": self.capture_resolution, "rtbufsize": "64M", "fflags": "nobuffer", "flags": "low_delay"},
                    {"video_size": self.capture_resolution, "rtbufsize": "64M"},
                    {"video_size": self.capture_resolution, "vcodec": "mjpeg", "rtbufsize": "64M"},
                    {"video_size": self.capture_resolution},
                ]
            )
        option_candidates.extend(
            [
                {"rtbufsize": "64M", "fflags": "nobuffer", "flags": "low_delay"},
                {"rtbufsize": "64M"},
                {"vcodec": "mjpeg", "rtbufsize": "64M"},
                {},
            ]
        )
        last_err: Exception | None = None
        for tgt in targets:
            for opts in option_candidates:
                try:
                    return av.open(tgt, format="dshow", options=opts, timeout=5.0)
                except Exception as exc:
                    last_err = exc
        assert last_err is not None
        raise last_err

    def _run_opencv_fallback(self) -> bool:
        """Fallback via OpenCV DirectShow/MSMF when FFmpeg dshow cannot open a USB/virtual device."""
        if self.dshow_index is None:
            return False

        cap = None
        for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
            try:
                c = cv2.VideoCapture(int(self.dshow_index), backend)
                if c is not None and c.isOpened():
                    try:
                        c.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    except Exception:
                        pass
                    if self.capture_resolution and "x" in self.capture_resolution.lower():
                        try:
                            rw, rh = self.capture_resolution.lower().split("x", 1)
                            c.set(cv2.CAP_PROP_FRAME_WIDTH, int(rw))
                            c.set(cv2.CAP_PROP_FRAME_HEIGHT, int(rh))
                        except Exception:
                            pass
                    cap = c
                    break
                if c is not None:
                    c.release()
            except Exception:
                pass

        if cap is None:
            return False

        fps_count = 0
        fps_timer = time.perf_counter()
        measured_fps = 0.0
        got_any_frame = False
        try:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                ok, bgr = cap.read()
                if not ok or bgr is None or bgr.size == 0:
                    if not got_any_frame:
                        return False
                    time.sleep(0.03)
                    continue
                got_any_frame = True
                now = time.perf_counter()
                fps_count, fps_timer, measured_fps = self._handle_raw_bgr(
                    bgr, now, fps_count, fps_timer, measured_fps
                )
                interval = (1.0 / max(5, self._target_fps)) if self._priority else 0.125
                elapsed = time.perf_counter() - t0
                if elapsed < interval:
                    self._stop_event.wait(interval - elapsed)
            return True
        finally:
            try:
                cap.release()
            except Exception:
                pass

    def _handle_raw_bgr(
        self,
        bgr: np.ndarray,
        now: float,
        fps_count: int,
        fps_timer: float,
        measured_fps: float,
    ) -> Tuple[int, float, float]:
        h, w = bgr.shape[:2]
        with self._lock:
            self._input_size = (w, h)
        tw, th = self._target_w, self._target_h

        if self._is_iriun and _is_iriun_standby_frame(bgr):
            if not self._in_standby or self._last_standby_size != (tw, th):
                self._in_standby = True
                self._last_standby_size = (tw, th)
                self._update_frame(make_plain_text_frame(tw, th, "No Input Detected"), "NO SIGNAL", 0.0)
            return 0, now, 0.0

        self._in_standby = False
        self._last_standby_size = (0, 0)
        if self.mirror:
            bgr = cv2.flip(bgr, 1)
        fitted = fit_frame_to_canvas(bgr, tw, th, self._fit_mode)

        fps_count += 1
        if now - fps_timer >= 1.0:
            measured_fps = fps_count / (now - fps_timer)
            fps_count = 0
            fps_timer = now

        self._update_frame(fitted, "LIVE", measured_fps)
        return fps_count, fps_timer, measured_fps

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self._in_standby = False
            self._last_standby_size = (0, 0)
            tw, th = self._target_w, self._target_h
            self._update_frame(
                make_slate(tw, th, self.label, f"Connecting to {self.device_name}...", (220, 165, 45)),
                "CONNECTING",
                0.0,
            )
            container = None
            try:
                container = self._open_container()
                stream = container.streams.video[0]
                stream.thread_count = 1

                fps_count = 0
                fps_timer = time.perf_counter()
                measured_fps = 0.0
                last_decode_at = 0.0

                for packet in container.demux(stream):
                    if self._stop_event.is_set():
                        break
                    if not self._priority:
                        now_chk = time.perf_counter()
                        if now_chk - last_decode_at < 0.12:
                            continue
                    for frame in packet.decode():
                        if self._stop_event.is_set():
                            break
                        now = time.perf_counter()
                        if not self._priority and (now - last_decode_at < 0.12):
                            continue
                        last_decode_at = now
                        bgr = frame.to_ndarray(format="bgr24")
                        fps_count, fps_timer, measured_fps = self._handle_raw_bgr(
                            bgr, now, fps_count, fps_timer, measured_fps
                        )
            except Exception as exc:
                if container is None and not self._stop_event.is_set():
                    if self._run_opencv_fallback():
                        continue
                tw, th = self._target_w, self._target_h
                msg = str(exc).splitlines()[0][:64]
                self._update_frame(
                    make_slate(tw, th, self.label, f"Waiting for signal ({msg})", (60, 75, 220)),
                    "NO SIGNAL",
                    0.0,
                )
            finally:
                if container is not None:
                    try:
                        container.close()
                    except Exception:
                        pass

            if not self._stop_event.is_set():
                self._stop_event.wait(1.5)


class TestPatternSource(VideoSource):
    """Built-in broadcast color bars + live clock test pattern."""

    def __init__(
        self,
        source_id: str,
        label: str = "Color Bars (Standby)",
        width: int = 1280,
        height: int = 720,
        target_fps: int = 15,
    ) -> None:
        super().__init__(
            source_id=source_id,
            label=label,
            kind="pattern",
            width=width,
            height=height,
            target_fps=target_fps,
        )

    def _run(self) -> None:
        # Standard SMPTE-inspired 7-bar BGR colors
        bars = [
            (191, 191, 191),  # White/Gray
            (0, 191, 191),    # Yellow
            (191, 191, 0),    # Cyan
            (0, 191, 0),      # Green
            (191, 0, 191),    # Magenta
            (0, 0, 191),      # Red
            (191, 0, 0),      # Blue
        ]
        while not self._stop_event.is_set():
            tw, th = self._target_w, self._target_h
            img = np.zeros((th, tw, 3), dtype=np.uint8)
            bar_h = int(th * 0.72)
            bar_w = tw // len(bars)
            for i, color in enumerate(bars):
                x0 = i * bar_w
                x1 = tw if i == len(bars) - 1 else (i + 1) * bar_w
                img[:bar_h, x0:x1] = color

            # Lower slate
            img[bar_h:, :] = (22, 24, 30)
            clock_str = time.strftime("%H:%M:%S")
            scale = max(0.6, tw / 1280.0)
            cv2.putText(
                img,
                f"{self.label}   |   {clock_str}",
                (int(36 * scale), bar_h + int((th - bar_h) * 0.62)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9 * scale,
                (235, 240, 248),
                max(1, int(2 * scale)),
                cv2.LINE_AA,
            )
            self._update_frame(img, "LIVE", float(self._target_fps))
            self._stop_event.wait(1.0)


class ImageSource(VideoSource):
    """Static image / graphic slide source (PNG, JPG, BMP)."""

    def __init__(
        self,
        source_id: str,
        image_path: str,
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        fit_mode: str = "contain",
    ) -> None:
        p = Path(image_path)
        super().__init__(
            source_id=source_id,
            label=label or p.name,
            kind="image",
            width=width,
            height=height,
            target_fps=5,
            fit_mode=fit_mode,
        )
        self.image_path = str(p)

    def _run(self) -> None:
        raw = cv2.imread(self.image_path, cv2.IMREAD_COLOR)
        last_size = (0, 0)
        while not self._stop_event.is_set():
            tw, th = self._target_w, self._target_h
            if (tw, th) != last_size:
                if raw is None:
                    frame = make_slate(tw, th, self.label, "Could not load image", (60, 75, 220))
                    self._update_frame(frame, "ERROR", 0.0)
                else:
                    frame = fit_frame_to_canvas(raw, tw, th, self._fit_mode)
                    self._update_frame(frame, "LIVE", 5.0)
                last_size = (tw, th)
            self._stop_event.wait(0.25)


class VideoFileSource(VideoSource):
    """Local video file input (MP4, MKV, MOV, AVI, WEBM, etc.) via PyAV with loop/pause/restart."""

    VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".m4v", ".ts", ".wmv"}

    def __init__(
        self,
        source_id: str,
        video_path: str,
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        fit_mode: str = "contain",
        mirror: bool = False,
        loop: bool = True,
        use_hw_accel: bool = True,
    ) -> None:
        p = Path(video_path)
        super().__init__(
            source_id=source_id,
            label=label or p.name,
            kind="video",
            width=width,
            height=height,
            target_fps=30,
            fit_mode=fit_mode,
        )
        self.video_path = str(p)
        self.mirror = mirror
        self.loop = loop
        self.use_hw_accel = use_hw_accel
        self._paused = False
        self._restart_requested = False
        self._input_size: Tuple[int, int] = (0, 0)

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused

    def toggle_pause(self) -> bool:
        with self._lock:
            self._paused = not self._paused
            return self._paused

    def set_loop(self, loop: bool) -> None:
        with self._lock:
            self.loop = loop

    def restart(self) -> None:
        with self._lock:
            self._restart_requested = True
            self._paused = False

    def get_input_size(self) -> Tuple[int, int]:
        with self._lock:
            return self._input_size

    def _open_video_container(self) -> av.container.InputContainer:
        if self.use_hw_accel and sys.platform == "win32":
            try:
                from av.codec.hwaccel import HWAccel
                from .hwaccel import detect_hw_capabilities

                hw_info = detect_hw_capabilities()
                for dev_type in hw_info.decoders:
                    try:
                        hw = HWAccel(device_type=dev_type, allow_software_fallback=True)
                        return av.open(self.video_path, hwaccel=hw)
                    except Exception:
                        continue
            except Exception:
                pass
        return av.open(self.video_path)

    def _run(self) -> None:
        last_bgr: Optional[np.ndarray] = None
        while not self._stop_event.is_set():
            container = None
            try:
                container = self._open_video_container()
                stream = container.streams.video[0]
                stream.thread_count = 2
                rate = stream.average_rate or stream.guessed_rate
                native_fps = float(rate) if rate and float(rate) > 1.0 else 30.0
                native_fps = max(5.0, min(60.0, native_fps))
                frame_interval = 1.0 / native_fps

                fps_count = 0
                fps_timer = time.perf_counter()
                measured_fps = native_fps
                next_frame_time = time.perf_counter()

                while not self._stop_event.is_set():
                    with self._lock:
                        want_restart = self._restart_requested
                        self._restart_requested = False
                        paused = self._paused
                        loop_enabled = self.loop

                    if want_restart:
                        try:
                            container.seek(0)
                            next_frame_time = time.perf_counter()
                        except Exception:
                            break

                    if paused:
                        if last_bgr is not None:
                            tw, th = self._target_w, self._target_h
                            disp = cv2.flip(last_bgr, 1) if self.mirror else last_bgr
                            self._update_frame(fit_frame_to_canvas(disp, tw, th, self._fit_mode), "PAUSED", 0.0)
                        self._stop_event.wait(0.05)
                        next_frame_time = time.perf_counter()
                        continue

                    decoded_any = False
                    for packet in container.demux(stream):
                        if self._stop_event.is_set():
                            break
                        with self._lock:
                            if self._restart_requested or self._paused:
                                break
                        for frame in packet.decode():
                            if self._stop_event.is_set():
                                break
                            decoded_any = True
                            bgr = frame.to_ndarray(format="bgr24")
                            last_bgr = bgr
                            with self._lock:
                                self._input_size = (frame.width, frame.height)
                            disp = cv2.flip(bgr, 1) if self.mirror else bgr
                            tw, th = self._target_w, self._target_h
                            fitted = fit_frame_to_canvas(disp, tw, th, self._fit_mode)

                            fps_count += 1
                            now = time.perf_counter()
                            if now - fps_timer >= 1.0:
                                measured_fps = fps_count / (now - fps_timer)
                                fps_count = 0
                                fps_timer = now

                            self._update_frame(fitted, "LIVE", measured_fps)

                            next_frame_time += frame_interval
                            delay = next_frame_time - time.perf_counter()
                            if delay > 0:
                                self._stop_event.wait(min(delay, 0.25))
                            elif delay < -0.5:
                                next_frame_time = time.perf_counter()

                            with self._lock:
                                if self._restart_requested or self._paused:
                                    break
                        with self._lock:
                            if self._restart_requested or self._paused:
                                break

                    with self._lock:
                        if self._restart_requested or self._paused:
                            continue

                    # End of stream reached
                    if loop_enabled:
                        try:
                            container.seek(0)
                            next_frame_time = time.perf_counter()
                            if not decoded_any:
                                break
                        except Exception:
                            break
                    else:
                        with self._lock:
                            self._paused = True
                        if last_bgr is not None:
                            tw, th = self._target_w, self._target_h
                            disp = cv2.flip(last_bgr, 1) if self.mirror else last_bgr
                            self._update_frame(fit_frame_to_canvas(disp, tw, th, self._fit_mode), "ENDED", 0.0)
            except Exception as exc:
                tw, th = self._target_w, self._target_h
                msg = str(exc).splitlines()[0][:64]
                self._update_frame(
                    make_slate(tw, th, self.label, f"Video error ({msg})", (60, 75, 220)),
                    "ERROR",
                    0.0,
                )
                self._stop_event.wait(1.5)
            finally:
                if container is not None:
                    try:
                        container.close()
                    except Exception:
                        pass


class _BITMAPINFOHEADER(Structure):
    _fields_ = [
        ("biSize", c_uint32),
        ("biWidth", c_int),
        ("biHeight", c_int),
        ("biPlanes", c_uint16),
        ("biBitCount", c_uint16),
        ("biCompression", c_uint32),
        ("biSizeImage", c_uint32),
        ("biXPelsPerMeter", c_int),
        ("biYPelsPerMeter", c_int),
        ("biClrUsed", c_uint32),
        ("biClrImportant", c_uint32),
    ]


class WindowSource(VideoSource):
    """Specific application Window Capture using Win32 PrintWindow (works even when covered)."""

    def __init__(
        self,
        source_id: str,
        hwnd: int,
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        target_fps: int = 30,
        fit_mode: str = "contain",
        mirror: bool = False,
    ) -> None:
        super().__init__(
            source_id=source_id,
            label=label or f"Window {hwnd}",
            kind="window",
            width=width,
            height=height,
            target_fps=target_fps,
            fit_mode=fit_mode,
        )
        self.hwnd = int(hwnd)
        self.mirror = mirror
        self._input_size: Tuple[int, int] = (0, 0)
        self._dib_buf: Optional[np.ndarray] = None

    def get_input_size(self) -> Tuple[int, int]:
        with self._lock:
            return self._input_size

    def _capture_hwnd_bgr(self, hwnd: int) -> Tuple[Optional[np.ndarray], str]:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        # Declare 64-bit safe argtypes/restype for Win32 GDI/User32 handles & pointers
        if not getattr(self, "_gdi_typed", False):
            user32.IsWindow.argtypes = [wintypes.HWND]
            user32.IsWindow.restype = wintypes.BOOL
            user32.IsIconic.argtypes = [wintypes.HWND]
            user32.IsIconic.restype = wintypes.BOOL
            user32.GetWindowRect.argtypes = [wintypes.HWND, POINTER(wintypes.RECT)]
            user32.GetWindowRect.restype = wintypes.BOOL
            user32.GetWindowDC.argtypes = [wintypes.HWND]
            user32.GetWindowDC.restype = wintypes.HDC
            user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
            user32.ReleaseDC.restype = c_int
            user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
            user32.PrintWindow.restype = wintypes.BOOL

            gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
            gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, c_int, c_int]
            gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
            gdi32.SelectObject.argtypes = [wintypes.HDC, c_void_p]
            gdi32.SelectObject.restype = c_void_p
            gdi32.DeleteObject.argtypes = [c_void_p]
            gdi32.DeleteObject.restype = wintypes.BOOL
            gdi32.DeleteDC.argtypes = [wintypes.HDC]
            gdi32.DeleteDC.restype = wintypes.BOOL
            gdi32.GetDIBits.argtypes = [
                wintypes.HDC,
                wintypes.HBITMAP,
                wintypes.UINT,
                wintypes.UINT,
                c_void_p,
                POINTER(_BITMAPINFOHEADER),
                wintypes.UINT,
            ]
            gdi32.GetDIBits.restype = c_int
            self._gdi_typed = True

        if not user32.IsWindow(hwnd):
            return None, "CLOSED"
        if user32.IsIconic(hwnd):
            return None, "MINIMIZED"

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, byref(rect)):
            return None, "ERROR"

        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 4 or h <= 4:
            return None, "MINIMIZED"

        hdc_win = user32.GetWindowDC(hwnd)
        if not hdc_win:
            return None, "ERROR"
        hdc_mem = None
        hbm = None
        old_obj = None
        try:
            hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
            hbm = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
            if not hdc_mem or not hbm:
                return None, "ERROR"
            old_obj = gdi32.SelectObject(hdc_mem, hbm)

            # PW_RENDERFULLCONTENT (2) captures DirectComposition / hardware-accelerated apps
            ok = user32.PrintWindow(hwnd, hdc_mem, 2)
            if not ok:
                ok = user32.PrintWindow(hwnd, hdc_mem, 0)
            if not ok:
                return None, "ERROR"

            bmi = _BITMAPINFOHEADER()
            bmi.biSize = sizeof(_BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h  # Top-down DIB
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0  # BI_RGB

            if self._dib_buf is None or self._dib_buf.shape[:2] != (h, w):
                self._dib_buf = np.empty((h, w, 4), dtype=np.uint8)
            buf = self._dib_buf
            lines = gdi32.GetDIBits(hdc_mem, hbm, 0, h, c_void_p(buf.ctypes.data), byref(bmi), 0)
            if lines <= 0:
                return None, "ERROR"
            return np.ascontiguousarray(buf[:, :, :3]), "LIVE"
        finally:
            if old_obj and hdc_mem:
                gdi32.SelectObject(hdc_mem, old_obj)
            if hbm:
                gdi32.DeleteObject(hbm)
            if hdc_mem:
                gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_win)

    def _run(self) -> None:
        if sys.platform != "win32":
            tw, th = self._target_w, self._target_h
            self._update_frame(make_slate(tw, th, self.label, "Window capture requires Windows"), "ERROR", 0.0)
            return

        fps_count = 0
        fps_timer = time.perf_counter()
        measured_fps = 0.0

        while not self._stop_event.is_set():
            t0 = time.perf_counter()
            tw, th = self._target_w, self._target_h
            try:
                bgr, state = self._capture_hwnd_bgr(self.hwnd)
                if bgr is not None:
                    with self._lock:
                        self._input_size = (bgr.shape[1], bgr.shape[0])
                    if self.mirror:
                        bgr = cv2.flip(bgr, 1)
                    fitted = fit_frame_to_canvas(bgr, tw, th, self._fit_mode)
                    fps_count += 1
                    now = time.perf_counter()
                    if now - fps_timer >= 1.0:
                        measured_fps = fps_count / (now - fps_timer)
                        fps_count = 0
                        fps_timer = now
                    self._update_frame(fitted, "LIVE", measured_fps)
                elif state == "MINIMIZED":
                    self._update_frame(
                        make_slate(tw, th, self.label, "Window minimized (restore window to capture)", (220, 165, 45)),
                        "MINIMIZED",
                        0.0,
                    )
                    self._stop_event.wait(0.35)
                elif state == "CLOSED":
                    self._update_frame(
                        make_slate(tw, th, self.label, "Window closed (select another window)", (60, 75, 220)),
                        "CLOSED",
                        0.0,
                    )
                    self._stop_event.wait(0.5)
                else:
                    self._update_frame(
                        make_slate(tw, th, self.label, "Window capture failed / waiting", (60, 75, 220)),
                        "ERROR",
                        0.0,
                    )
                    self._stop_event.wait(0.35)
            except Exception as exc:
                self._update_frame(
                    make_slate(tw, th, self.label, f"Window error: {str(exc)[:56]}", (60, 75, 220)),
                    "ERROR",
                    0.0,
                )
                self._stop_event.wait(0.5)

            interval = (1.0 / max(5, self._target_fps)) if self._priority else 0.125
            elapsed = time.perf_counter() - t0
            if elapsed < interval:
                self._stop_event.wait(interval - elapsed)


class _NDIRecvSourceStruct(Structure):
    _fields_ = [("p_ndi_name", c_char_p), ("p_url_address", c_char_p)]


class _NDIRecvCreateV3(Structure):
    _fields_ = [
        ("source_to_connect_to", _NDIRecvSourceStruct),
        ("color_format", c_int),
        ("bandwidth", c_int),
        ("allow_video_fields", c_bool),
        ("p_ndi_recv_name", c_char_p),
    ]


class _NDIRecvVideoFrameV2(Structure):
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


class NDIInputSource(VideoSource):
    """Receive an NDI video stream from another device/app on the network or localhost."""

    FOURCC_RGBX = ord("R") | (ord("G") << 8) | (ord("B") << 16) | (ord("X") << 24)
    FOURCC_RGBA = ord("R") | (ord("G") << 8) | (ord("B") << 16) | (ord("A") << 24)

    def __init__(
        self,
        source_id: str,
        ndi_name: str,
        ndi_url: str = "",
        label: Optional[str] = None,
        width: int = 1280,
        height: int = 720,
        fit_mode: str = "contain",
        mirror: bool = False,
    ) -> None:
        super().__init__(
            source_id=source_id,
            label=label or ndi_name,
            kind="ndi",
            width=width,
            height=height,
            target_fps=30,
            fit_mode=fit_mode,
        )
        self.ndi_name = ndi_name
        self.ndi_url = ndi_url
        self.mirror = mirror
        self._input_size: Tuple[int, int] = (0, 0)

    def get_input_size(self) -> Tuple[int, int]:
        with self._lock:
            return self._input_size

    def _run(self) -> None:
        from .outputs import find_ndi_dll

        dll_path = find_ndi_dll()
        if not dll_path:
            tw, th = self._target_w, self._target_h
            self._update_frame(make_slate(tw, th, self.label, "NDI Runtime DLL not found", (60, 75, 220)), "ERROR", 0.0)
            return

        while not self._stop_event.is_set():
            tw, th = self._target_w, self._target_h
            self._update_frame(
                make_slate(tw, th, self.label, f"Connecting NDI: {self.ndi_name}...", (220, 165, 45)),
                "CONNECTING",
                0.0,
            )

            lib = None
            recv = None
            try:
                lib = ctypes.CDLL(dll_path)
                lib.NDIlib_initialize.restype = c_bool
                lib.NDIlib_recv_create_v3.argtypes = [POINTER(_NDIRecvCreateV3)]
                lib.NDIlib_recv_create_v3.restype = c_void_p
                lib.NDIlib_recv_destroy.argtypes = [c_void_p]
                lib.NDIlib_recv_capture_v2.argtypes = [
                    c_void_p,
                    POINTER(_NDIRecvVideoFrameV2),
                    c_void_p,
                    c_void_p,
                    c_uint32,
                ]
                lib.NDIlib_recv_capture_v2.restype = c_int
                lib.NDIlib_recv_free_video_v2.argtypes = [c_void_p, POINTER(_NDIRecvVideoFrameV2)]

                if not lib.NDIlib_initialize():
                    raise RuntimeError("NDIlib_initialize() failed")

                src_struct = _NDIRecvSourceStruct(
                    p_ndi_name=self.ndi_name.encode("utf-8"),
                    p_url_address=self.ndi_url.encode("utf-8") if self.ndi_url else None,
                )
                cfg = _NDIRecvCreateV3(
                    source_to_connect_to=src_struct,
                    color_format=0,  # NDIlib_recv_color_format_BGRX_BGRA
                    bandwidth=100,   # NDIlib_recv_bandwidth_highest
                    allow_video_fields=False,  # Progressive low-latency path (avoids deinterlace buffer)
                    p_ndi_recv_name=f"VideoSwitcher-{self.source_id}".encode("utf-8"),
                )
                recv = lib.NDIlib_recv_create_v3(byref(cfg))
                if not recv:
                    raise RuntimeError("NDIlib_recv_create_v3() returned NULL")

                fps_count = 0
                fps_timer = time.perf_counter()
                measured_fps = 0.0
                last_frame_at = time.perf_counter()
                last_convert_at = 0.0

                while not self._stop_event.is_set():
                    vf = _NDIRecvVideoFrameV2()
                    frame_type = lib.NDIlib_recv_capture_v2(recv, byref(vf), None, None, 40)
                    if frame_type == 1:  # NDIlib_frame_type_video
                        # Drain any newer queued NDI frames immediately to eliminate receiver buffer lag
                        for _ in range(16):
                            next_vf = _NDIRecvVideoFrameV2()
                            next_type = lib.NDIlib_recv_capture_v2(recv, byref(next_vf), None, None, 0)
                            if next_type == 1:
                                lib.NDIlib_recv_free_video_v2(recv, byref(vf))
                                vf = next_vf
                            elif next_type == 0:
                                break
                        try:
                            now = time.perf_counter()
                            last_frame_at = now
                            if not self._priority and (now - last_convert_at < 0.12):
                                continue
                            last_convert_at = now
                            if vf.p_data and vf.xres > 0 and vf.yres > 0 and vf.line_stride_in_bytes >= vf.xres * 4:
                                raw = np.ctypeslib.as_array(
                                    cast(vf.p_data, POINTER(c_uint8)),
                                    shape=(vf.yres, vf.line_stride_in_bytes),
                                )
                                pixels = raw[:, : vf.xres * 4].reshape((vf.yres, vf.xres, 4))
                                if vf.FourCC in (self.FOURCC_RGBX, self.FOURCC_RGBA):
                                    bgr = cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)
                                else:
                                    bgr = cv2.cvtColor(pixels, cv2.COLOR_BGRA2BGR)

                                with self._lock:
                                    self._input_size = (vf.xres, vf.yres)
                                if self.mirror:
                                    bgr = cv2.flip(bgr, 1)

                                tw, th = self._target_w, self._target_h
                                fitted = fit_frame_to_canvas(bgr, tw, th, self._fit_mode)

                                fps_count += 1
                                if now - fps_timer >= 1.0:
                                    measured_fps = fps_count / (now - fps_timer)
                                    fps_count = 0
                                    fps_timer = now

                                self._update_frame(fitted, "LIVE", measured_fps)
                        finally:
                            lib.NDIlib_recv_free_video_v2(recv, byref(vf))
                    else:
                        if time.perf_counter() - last_frame_at > 2.5:
                            tw, th = self._target_w, self._target_h
                            self._update_frame(
                                make_slate(tw, th, self.label, "Waiting for NDI frames...", (220, 165, 45)),
                                "NO SIGNAL",
                                0.0,
                            )
            except Exception as exc:
                tw, th = self._target_w, self._target_h
                self._update_frame(
                    make_slate(tw, th, self.label, f"NDI error: {str(exc)[:56]}", (60, 75, 220)),
                    "ERROR",
                    0.0,
                )
            finally:
                if recv is not None and lib is not None:
                    try:
                        lib.NDIlib_recv_destroy(recv)
                    except Exception:
                        pass

            if not self._stop_event.is_set():
                self._stop_event.wait(1.2)
