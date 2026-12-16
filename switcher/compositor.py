"""Real-time video switcher compositor: Program/Preview, transitions, T-bar, FTB, and PiP."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from typing import Dict, List, Optional

import cv2
import numpy as np

from .outputs import NDIOutput, VirtualCamOutput
from .sources import VideoSource, make_slate


def _blend_frames(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    progress: float,
    style: str,
) -> np.ndarray:
    """Blend from frame_a (0.0) to frame_b (1.0) using the selected transition style."""
    t = max(0.0, min(1.0, progress))
    if t <= 0.0:
        return frame_a
    if t >= 1.0:
        return frame_b

    h, w = frame_a.shape[:2]

    if style == "wipe_left":
        split = max(1, min(w - 1, int(w * t)))
        out = frame_a.copy()
        out[:, :split] = frame_b[:, :split]
        cv2.line(out, (split, 0), (split, h), (245, 245, 245), 2)
        return out

    if style == "wipe_right":
        split = max(1, min(w - 1, int(w * (1.0 - t))))
        out = frame_a.copy()
        out[:, split:] = frame_b[:, split:]
        cv2.line(out, (split, 0), (split, h), (245, 245, 245), 2)
        return out

    if style == "slide":
        offset = max(1, min(w - 1, int(w * t)))
        out = np.empty_like(frame_a)
        out[:, :offset] = frame_b[:, w - offset :]
        out[:, offset:] = frame_a[:, : w - offset]
        return out

    # Default: smooth cross-dissolve ("fade")
    return cv2.addWeighted(frame_a, 1.0 - t, frame_b, t, 0.0)


def _overlay_pip(
    base: np.ndarray,
    pip_frame: np.ndarray,
    corner: str,
    scale: float,
) -> np.ndarray:
    """Composite a Picture-in-Picture window over the base frame."""
    bh, bw = base.shape[:2]
    ph, pw = pip_frame.shape[:2]
    target_w = max(80, int(bw * max(0.15, min(0.5, scale))))
    target_h = max(45, int(round(target_w * ph / max(1, pw))))
    if target_h > int(bh * 0.6):
        target_h = int(bh * 0.6)
        target_w = max(80, int(round(target_h * pw / max(1, ph))))

    resized = cv2.resize(pip_frame, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
    margin = max(14, int(bw * 0.02))

    if corner == "top_left":
        x0, y0 = margin, margin
    elif corner == "top_right":
        x0, y0 = bw - target_w - margin, margin
    elif corner == "bottom_left":
        x0, y0 = margin, bh - target_h - margin
    else:  # bottom_right
        x0, y0 = bw - target_w - margin, bh - target_h - margin

    x0 = max(0, min(bw - target_w, x0))
    y0 = max(0, min(bh - target_h, y0))

    out = base.copy()
    # Soft drop shadow
    shadow_pad = 4
    sx0 = max(0, x0 + shadow_pad)
    sy0 = max(0, y0 + shadow_pad)
    sx1 = min(bw, x0 + target_w + shadow_pad)
    sy1 = min(bh, y0 + target_h + shadow_pad)
    out[sy0:sy1, sx0:sx1] = (out[sy0:sy1, sx0:sx1].astype(np.uint16) * 45 // 100).astype(np.uint8)

    out[y0 : y0 + target_h, x0 : x0 + target_w] = resized
    cv2.rectangle(out, (x0, y0), (x0 + target_w - 1, y0 + target_h - 1), (235, 240, 248), 2)
    return out


class SwitcherEngine:
    """Coordinates video inputs, transitions, PiP, and OBS outputs at steady FPS."""

    def __init__(self, width: int = 1920, height: int = 1080, fps: int = 30) -> None:
        self._lock = threading.Lock()
        self.width = width
        self.height = height
        self.fps = fps

        self._sources: Dict[str, VideoSource] = {}
        self._slot_order: List[str] = []
        self._retired_sources: List[VideoSource] = []

        self.program_id: str = ""
        self.preview_id: str = ""

        # Transition state
        self.transition_style: str = "fade"
        self.transition_duration_ms: int = 600
        self._auto_active: bool = False
        self._auto_start_time: float = 0.0
        self._tbar_progress: float = 0.0  # 0.0 = pure program, 1.0 = pure preview

        # Fade to black
        self.ftb_enabled: bool = False
        self._ftb_level: float = 0.0  # 0.0 = visible, 1.0 = black

        # Picture-in-Picture
        self.pip_enabled: bool = False
        self.pip_source_id: str = ""
        self.pip_corner: str = "bottom_right"
        self.pip_scale: float = 0.28

        # Rendered outputs
        self._program_frame: np.ndarray = make_slate(width, height, "PROGRAM", "No source selected")
        self._preview_frame: np.ndarray = make_slate(width, height, "PREVIEW", "No source selected")
        self._program_seq: int = 1
        self._preview_seq: int = 1
        self._output_fps: float = 0.0

        # OBS Backends
        self.ndi_output = NDIOutput("Video Switcher (Program)")
        self.ndi_preview_output = NDIOutput("Video Switcher (Preview)")
        self.vcam_output = VirtualCamOutput()

        self._stop_event = threading.Event()
        self._wakeup_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_slot(self, slot_id: str, source: VideoSource) -> None:
        old_source: Optional[VideoSource] = None
        with self._lock:
            source.set_target_size(self.width, self.height)
            source.set_target_fps(self.fps)
            old_source = self._sources.get(slot_id)
            self._sources[slot_id] = source
            if slot_id not in self._slot_order:
                self._slot_order.append(slot_id)
            if not self.program_id:
                self.program_id = slot_id
            if not self.preview_id:
                self.preview_id = slot_id
            if not self.pip_source_id:
                self.pip_source_id = slot_id

        source.start()
        if old_source is not None and old_source is not source:
            old_source.stop(wait=False)
            with self._lock:
                self._retired_sources = [s for s in self._retired_sources if s._thread is not None and s._thread.is_alive()]
                self._retired_sources.append(old_source)
        self._wakeup_event.set()

    def remove_slot(self, slot_id: str) -> None:
        old_source: Optional[VideoSource] = None
        with self._lock:
            old_source = self._sources.pop(slot_id, None)
            if slot_id in self._slot_order:
                self._slot_order.remove(slot_id)
            fallback = self._slot_order[0] if self._slot_order else ""
            if self.program_id == slot_id:
                self.program_id = fallback
            if self.preview_id == slot_id:
                self.preview_id = fallback
            if self.pip_source_id == slot_id:
                self.pip_source_id = fallback
        if old_source is not None:
            old_source.stop(wait=False)
            with self._lock:
                self._retired_sources = [s for s in self._retired_sources if s._thread is not None and s._thread.is_alive()]
                self._retired_sources.append(old_source)

    def get_source(self, slot_id: str) -> Optional[VideoSource]:
        with self._lock:
            return self._sources.get(slot_id)

    def set_output_format(self, width: int, height: int, fps: int) -> None:
        restart_vcam = False
        with self._lock:
            self.width = width
            self.height = height
            self.fps = fps
            for src in self._sources.values():
                src.set_target_size(width, height)
                src.set_target_fps(fps)
            if self.vcam_output.active:
                restart_vcam = True

        if restart_vcam:
            self.vcam_output.start(width, height, fps)
        self._wakeup_event.set()

    def select_preview(self, slot_id: str) -> None:
        with self._lock:
            if slot_id in self._sources:
                self.preview_id = slot_id
        self._wakeup_event.set()

    def cut_to(self, slot_id: Optional[str] = None) -> None:
        """Cut directly to slot_id or perform a standard PVW <-> PGM swap."""
        with self._lock:
            self._auto_active = False
            self._tbar_progress = 0.0
            if slot_id is not None and slot_id in self._sources:
                if slot_id != self.program_id:
                    self.preview_id = self.program_id
                    self.program_id = slot_id
            else:
                self.program_id, self.preview_id = self.preview_id, self.program_id
        self._wakeup_event.set()

    def trigger_auto(self) -> None:
        with self._lock:
            if self.program_id == self.preview_id:
                return
            self._auto_active = True
            self._auto_start_time = time.perf_counter() - (
                self._tbar_progress * (self.transition_duration_ms / 1000.0)
            )
        self._wakeup_event.set()

    def set_tbar(self, progress: float) -> bool:
        """Update manual T-bar progress [0.0, 1.0]. Returns True if transition completed."""
        p = max(0.0, min(1.0, progress))
        completed = False
        with self._lock:
            self._auto_active = False
            self._tbar_progress = p
            if p >= 0.999:
                self.program_id, self.preview_id = self.preview_id, self.program_id
                self._tbar_progress = 0.0
                completed = True
        return completed

    def get_tbar_progress(self) -> float:
        with self._lock:
            return self._tbar_progress

    def is_transitioning(self) -> bool:
        with self._lock:
            return self._auto_active or self._tbar_progress > 0.001

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="SwitcherCompositor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wakeup_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self.vcam_output.stop()
        self.ndi_output.stop()
        self.ndi_preview_output.stop()
        with self._lock:
            sources = list(self._sources.values())
            retired = list(self._retired_sources)
            self._retired_sources.clear()
        for src in sources:
            src.stop(wait=True)
        for src in retired:
            src.stop(wait=True)

    def get_program_frame(self) -> np.ndarray:
        with self._lock:
            return self._program_frame

    def get_preview_frame(self) -> np.ndarray:
        with self._lock:
            return self._preview_frame

    def get_program_seq(self) -> int:
        with self._lock:
            return self._program_seq

    def get_preview_seq(self) -> int:
        with self._lock:
            return self._preview_seq

    def get_output_fps(self) -> float:
        with self._lock:
            return self._output_fps

    def _run(self) -> None:
        winmm = None
        if sys.platform == "win32":
            try:
                winmm = ctypes.windll.winmm
                winmm.timeBeginPeriod(1)
            except Exception:
                winmm = None

        fps_count = 0
        fps_timer = time.perf_counter()
        measured_fps = 0.0
        last_pgm_key: tuple = ()
        last_pvw_key: tuple = ()
        cached_composed: Optional[np.ndarray] = None
        cached_pvw: Optional[np.ndarray] = None
        next_deadline = time.perf_counter()

        try:
            while not self._stop_event.is_set():
                self._wakeup_event.clear()
                t0 = time.perf_counter()
                with self._lock:
                    w, h, fps = self.width, self.height, self.fps
                    pgm_id = self.program_id
                    pvw_id = self.preview_id
                    pip_id = self.pip_source_id
                    pgm_src = self._sources.get(pgm_id)
                    pvw_src = self._sources.get(pvw_id)
                    pip_enabled = self.pip_enabled
                    pip_src = self._sources.get(pip_id) if pip_enabled else None
                    pip_corner = self.pip_corner
                    pip_scale = self.pip_scale
                    style = self.transition_style
                    dur_s = max(0.05, self.transition_duration_ms / 1000.0)
                    ftb_target = 1.0 if self.ftb_enabled else 0.0

                    active_ids = {pgm_id, pvw_id}
                    if pip_enabled and pip_id:
                        active_ids.add(pip_id)
                    for sid, s in self._sources.items():
                        s.set_priority(sid in active_ids)

                    if self._auto_active:
                        elapsed_t = t0 - self._auto_start_time
                        prog = elapsed_t / dur_s
                        if prog >= 1.0:
                            self.program_id, self.preview_id = self.preview_id, self.program_id
                            pgm_id, pvw_id = pvw_id, pgm_id
                            self._auto_active = False
                            self._tbar_progress = 0.0
                            pgm_src, pvw_src = pvw_src, pgm_src
                            progress = 0.0
                        else:
                            self._tbar_progress = prog
                            progress = prog
                    else:
                        progress = self._tbar_progress

                # Smooth Fade-to-Black level update
                step = 1.0 / max(1.0, fps * 0.35)
                if self._ftb_level < ftb_target:
                    self._ftb_level = min(1.0, self._ftb_level + step)
                elif self._ftb_level > ftb_target:
                    self._ftb_level = max(0.0, self._ftb_level - step)

                pgm_seq_in = pgm_src.get_frame_seq() if pgm_src else 0
                pvw_seq_in = pvw_src.get_frame_seq() if pvw_src else 0
                pip_seq_in = pip_src.get_frame_seq() if (pip_enabled and pip_src) else 0

                pvw_key = (pvw_id, pvw_seq_in, w, h)
                pvw_changed = pvw_key != last_pvw_key or cached_pvw is None
                if pvw_changed:
                    pvw_raw = pvw_src.get_frame() if pvw_src else make_slate(w, h, "PREVIEW", "No Source")
                    if pvw_raw.shape[1] != w or pvw_raw.shape[0] != h:
                        pvw_raw = cv2.resize(pvw_raw, (w, h), interpolation=cv2.INTER_LINEAR)
                    cached_pvw = pvw_raw
                    last_pvw_key = pvw_key
                else:
                    pvw_raw = cached_pvw

                pgm_key = (
                    pgm_id,
                    pgm_seq_in,
                    pvw_id if progress > 0.001 else "",
                    pvw_seq_in if progress > 0.001 else 0,
                    round(progress, 3),
                    style if progress > 0.001 else "",
                    pip_enabled,
                    pip_id if pip_enabled else "",
                    pip_seq_in,
                    pip_corner if pip_enabled else "",
                    round(pip_scale, 2) if pip_enabled else 0.0,
                    round(self._ftb_level, 3),
                    w,
                    h,
                )
                pgm_changed = pgm_key != last_pgm_key or cached_composed is None
                if pgm_changed:
                    pgm_raw = pgm_src.get_frame() if pgm_src else make_slate(w, h, "PROGRAM", "No Source")
                    if pgm_raw.shape[1] != w or pgm_raw.shape[0] != h:
                        pgm_raw = cv2.resize(pgm_raw, (w, h), interpolation=cv2.INTER_LINEAR)

                    composed = _blend_frames(pgm_raw, pvw_raw, progress, style) if progress > 0.001 else pgm_raw

                    if pip_enabled and pip_src is not None and pip_src is not pgm_src:
                        pip_raw = pip_src.get_frame()
                        composed = _overlay_pip(composed, pip_raw, pip_corner, pip_scale)

                    if self._ftb_level > 0.001:
                        gain = 1.0 - self._ftb_level
                        composed = cv2.convertScaleAbs(composed, alpha=gain, beta=0)

                    composed = np.ascontiguousarray(composed)
                    cached_composed = composed
                    last_pgm_key = pgm_key
                else:
                    composed = cached_composed

                # Push to OBS outputs
                if self.vcam_output.active:
                    self.vcam_output.send_frame(composed)
                if self.ndi_output.active:
                    self.ndi_output.send_frame(composed, fps=fps)
                if self.ndi_preview_output.active:
                    self.ndi_preview_output.send_frame(pvw_raw, fps=fps)

                fps_count += 1
                now = time.perf_counter()
                if now - fps_timer >= 1.0:
                    measured_fps = fps_count / (now - fps_timer)
                    fps_count = 0
                    fps_timer = now

                with self._lock:
                    self._program_frame = composed
                    self._preview_frame = pvw_raw
                    if pgm_changed:
                        self._program_seq += 1
                    if pvw_changed:
                        self._preview_seq += 1
                    self._output_fps = measured_fps

                interval = 1.0 / max(5, fps)
                now_end = time.perf_counter()
                if next_deadline < now_end - interval:
                    next_deadline = now_end + interval
                else:
                    next_deadline += interval
                wait_s = next_deadline - now_end
                if wait_s > 0.0:
                    self._wakeup_event.wait(wait_s)
        finally:
            if winmm is not None:
                try:
                    winmm.timeEndPeriod(1)
                except Exception:
                    pass
