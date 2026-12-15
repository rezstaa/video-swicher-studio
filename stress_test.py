"""Comprehensive stress test for Video Switcher Studio (load, memory leak, rapid transitions, dynamic slots, EXE)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from typing import List

import cv2
import numpy as np
import psutil
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from switcher.outputs import NDIOutput
from switcher.sources import NDIInputSource, VideoFileSource
from switcher.ui import MainWindow


def _make_temp_video(path: str, width: int = 1280, height: int = 720, frames: int = 60) -> None:
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (width, height))
    for i in range(frames):
        frame = np.full((height, width, 3), ((i * 5) % 255, 110, (255 - i * 4) % 255), dtype=np.uint8)
        cv2.putText(frame, f"FRAME {i}", (40, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (255, 255, 255), 3)
        vw.write(frame)
    vw.release()


def run_stress_test() -> None:
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL, True)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)

    tmp_vid = os.path.join(tempfile.gettempdir(), "switcher_stress_clip.mp4")
    _make_temp_video(tmp_vid)

    proc = psutil.Process()
    ncpu = psutil.cpu_count() or 1

    # Start an external NDI test sender to stress NDIInputSource concurrently
    ext_ndi_sender = NDIOutput("StressTestNDI")
    ext_ndi_ok = ext_ndi_sender.start()
    ext_frame = np.full((720, 1280, 3), (50, 160, 210), dtype=np.uint8)
    stop_sender = threading.Event()

    def _pump_ext_ndi() -> None:
        while not stop_sender.is_set():
            ext_ndi_sender.send_frame(ext_frame, 30)
            stop_sender.wait(0.033)

    ext_thread = threading.Thread(target=_pump_ext_ndi, daemon=True)
    if ext_ndi_ok:
        ext_thread.start()

    win = MainWindow()
    win.show()
    for _ in range(25):
        app.processEvents()
        time.sleep(0.03)

    try:
        # ── Scenario 1: 8 Inputs + NDI + OBS Virtual Cam @ 1080p30 for 10s ─
        print("\n[Scenario 1] 8 Simultaneous Inputs + NDI + VirtualCam + PiP @ 1080p30 (10s)")
        ch6 = win.add_input_channel({"type": "video", "path": tmp_vid, "loop": True})
        ch7 = win.add_input_channel({"type": "pattern", "label": "Stress Bars 7"})
        ch8 = win.add_input_channel({"type": "pattern", "label": "Stress Bars 8"})
        if ext_ndi_ok:
            win._apply_channel_source(ch7, {"type": "ndi", "name": ext_ndi_sender.resolved_name})

        win.set_output_mode("both")  # NDI + OBS Virtual Cam simultaneously
        win.pip_chk.setChecked(True)
        assert win.engine.ndi_output.active, "NDI Output should be active"
        assert win.engine.vcam_output.active, "OBS Virtual Cam should be active"

        # Warm up 4.0s so NDI/DirectShow/DXGI finish initial buffer allocation
        for _ in range(120):
            app.processEvents()
            win._refresh_ui()
            time.sleep(0.033)

        mem_start_mb = proc.memory_info().rss / 1048576.0
        threads_start = proc.num_threads()
        proc.cpu_percent(None)
        fps_samples: List[float] = []
        t_start = time.perf_counter()
        while time.perf_counter() - t_start < 10.0:
            app.processEvents()
            win._refresh_ui()
            fps_val = win.engine.get_output_fps()
            if fps_val > 0:
                fps_samples.append(fps_val)
            time.sleep(0.033)

        cpu_raw = proc.cpu_percent(None)
        mem_end_mb = proc.memory_info().rss / 1048576.0
        threads_end = proc.num_threads()
        avg_fps = sum(fps_samples) / max(1, len(fps_samples))
        min_fps = min(fps_samples) if fps_samples else 0.0
        print(
            f"  FPS: avg={avg_fps:.1f}, min={min_fps:.1f} | "
            f"CPU: {cpu_raw/ncpu:.1f}% ({cpu_raw:.1f}% raw/{ncpu} cores) | "
            f"RAM: {mem_start_mb:.1f} -> {mem_end_mb:.1f} MB (delta {mem_end_mb - mem_start_mb:+.1f} MB) | "
            f"Threads: {threads_start} -> {threads_end}"
        )
        assert avg_fps >= 25.0, f"Output FPS dropped too low under 8-input load: {avg_fps:.1f}"
        assert (mem_end_mb - mem_start_mb) < 80.0, f"Memory leak detected: {mem_end_mb - mem_start_mb:.1f} MB"

        # ── Scenario 2: Rapid Transitions, Styles, FTB, PiP & Format Torture ─
        print("\n[Scenario 2] Rapid Transitions (60 CUT/AUTO cycles), FTB, PiP & Resolution Switching")
        styles = ["fade", "wipe_left", "wipe_right", "slide"]
        corners = ["bottom_right", "bottom_left", "top_right", "top_left"]
        t0 = time.perf_counter()
        for step in range(60):
            target = win.slot_ids[step % len(win.slot_ids)]
            win._on_card_clicked(target)
            if step % 3 == 0:
                win.engine.transition_style = styles[step % len(styles)]
                win.engine.transition_duration_ms = 120
                win._on_auto()
            else:
                win._on_cut()
            if step % 10 == 0:
                win.ftb_btn.toggle()
                c_idx = win.pip_corner_combo.findData(corners[(step // 10) % len(corners)])
                win.pip_corner_combo.setCurrentIndex(c_idx)
            if step in (15, 30, 45, 59):
                fmt_idx = (step // 15) % win.format_combo.count()
                win.format_combo.setCurrentIndex(fmt_idx)
            app.processEvents()
            win._refresh_ui()
            time.sleep(0.05)

        win.ftb_btn.setChecked(False)
        win.format_combo.setCurrentIndex(0)  # Back to 1080p30
        app.processEvents()
        print(f"  Completed 60 rapid switch/transition/format cycles in {time.perf_counter() - t0:.2f}s cleanly!")

        # ── Scenario 3: Dynamic Channel Churn (8 -> 10 -> 5 -> 8 -> 5) ─────
        print("\n[Scenario 3] Dynamic Channel Churn (Add/Remove Stress)")
        mem_pre_churn = proc.memory_info().rss / 1048576.0
        for cycle in range(3):
            added = [win.add_input_channel() for _ in range(3)]
            for _ in range(8):
                app.processEvents()
                win._refresh_ui()
                time.sleep(0.03)
            for sid in reversed(added):
                win.remove_input_channel(sid)
        for sid in (ch8, ch7, ch6):
            win.remove_input_channel(sid)
        for _ in range(15):
            app.processEvents()
            time.sleep(0.03)
        mem_post_churn = proc.memory_info().rss / 1048576.0
        assert len(win.slot_ids) == 5 and len(win.cards) == 5
        print(
            f"  3 churn cycles passed (slots back to 5) | "
            f"RAM: {mem_pre_churn:.1f} -> {mem_post_churn:.1f} MB | Threads: {proc.num_threads()}"
        )

        # ── Scenario 4: Sustained WindowSource Capture Stress ──────────────
        print("\n[Scenario 4] Sustained WindowSource PrintWindow Capture Stress (30 frames)")
        win_sub = (
            "import sys, time; from PySide6.QtWidgets import QApplication, QLabel; "
            "from switcher.sources import WindowSource; "
            "app=QApplication(sys.argv); lbl=QLabel('STRESS WIN'); lbl.resize(640,360); lbl.move(-2000,-2000); lbl.show(); "
            "app.processEvents(); ws=WindowSource('ws', hwnd=int(lbl.winId()), width=1920, height=1080, target_fps=30); "
            "ws.start(); t0=time.perf_counter(); [app.processEvents() or time.sleep(0.03) for _ in range(40)]; "
            "st, fps=ws.get_status(); f=ws.get_frame(); ws.stop(); "
            "print(f'  WindowSource status={st}, fps={fps:.1f}, shape={f.shape}'); assert st=='LIVE' and f.shape==(1080,1920,3)"
        )
        p_win = subprocess.run([sys.executable, "-c", win_sub], capture_output=True, text=True, timeout=15)
        print(p_win.stdout.strip())
        assert p_win.returncode == 0, p_win.stderr

    finally:
        stop_sender.set()
        if ext_ndi_ok:
            ext_thread.join(timeout=1.5)
        ext_ndi_sender.stop()
        win.close()
        app.processEvents()
        if os.path.exists(tmp_vid):
            os.remove(tmp_vid)

    # ── Scenario 5: Standalone Video Switcher.exe Cold-Start Stability ────
    exe_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Video Switcher.exe")
    if os.path.isfile(exe_path):
        print("\n[Scenario 5] Video Switcher.exe Launch & Teardown Stress (2x)")
        for run_idx in range(1, 3):
            t0 = time.perf_counter()
            res = subprocess.run([exe_path, "--smoke-test"], timeout=45)
            dt = time.perf_counter() - t0
            print(f"  EXE Run #{run_idx}: ExitCode={res.returncode}, Duration={dt:.2f}s")
            assert res.returncode == 0, f"EXE failed on run {run_idx}"

    print("\nALL STRESS TESTS PASSED!")


if __name__ == "__main__":
    run_stress_test()
