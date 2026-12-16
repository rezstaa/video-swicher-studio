"""End-to-end smoke test for Video Switcher devices, capture, compositor, NDI/VCam outputs, and Qt UI."""

from __future__ import annotations

import os
import sys
import time

from switcher.compositor import SwitcherEngine
from switcher.devices import list_cameras, list_monitors, list_ndi_sources, list_windows
from switcher.outputs import NDIOutput
from switcher.sources import CameraSource, DisplaySource, NDIInputSource, TestPatternSource, WindowSource


def test_pipeline() -> None:
    monitors = list_monitors()
    cameras = list_cameras()
    print(f"Detected monitors: {[m.label for m in monitors]}")
    print(f"Detected cameras:  {[c.label for c in cameras]}")
    assert len(monitors) >= 1, "Expected at least 1 monitor"
    iriun_list = [c.name for c in cameras if "iriun" in c.name.lower()]
    print(f"Detected Iriun cameras ({len(iriun_list)}): {iriun_list}")
    assert len(iriun_list) == 4, f"Expected 4 Iriun cameras, got {iriun_list}"

    engine = SwitcherEngine(width=1280, height=720, fps=30)
    engine.set_slot("ch1", DisplaySource("ch1", monitor_index=monitors[0].index, label=monitors[0].label))

    iriun = next((c for c in cameras if "iriun" in c.name.lower()), None)
    if iriun:
        engine.set_slot("ch2", CameraSource("ch2", device_name=iriun.name, alt_name=iriun.alt_name, label=iriun.name))
    else:
        engine.set_slot("ch2", TestPatternSource("ch2", label="Cam Fallback"))

    engine.set_slot("ch3", TestPatternSource("ch3", label="Color Bars"))
    engine.start()

    try:
        # Let capture threads produce frames
        time.sleep(1.5)
        s1 = engine.get_source("ch1")
        s1_status, s1_fps = s1.get_status()
        s2_status, s2_fps = engine.get_source("ch2").get_status()
        print(f"CH1 status={s1_status} (backend={getattr(s1, 'backend_used', '?')}), fps={s1_fps:.1f}")
        print(f"CH2 status={s2_status}, fps={s2_fps:.1f}")
        assert s1_status in ("LIVE", "PROTECTED"), f"Unexpected Display capture status: {s1_status}"
        assert engine.get_source("ch1").get_frame().shape == (720, 1280, 3)

        # Test NDI Output (Program & Preview)
        if engine.ndi_output.available:
            ndi_ok = engine.ndi_output.start()
            print("NDI Program start:", ndi_ok, "resolved:", engine.ndi_output.resolved_name, "err:", engine.ndi_output.last_error)
            assert ndi_ok, f"NDI start failed: {engine.ndi_output.last_error}"
            pvw_ndi_ok = engine.ndi_preview_output.start()
            print("NDI Preview start:", pvw_ndi_ok, "resolved:", engine.ndi_preview_output.resolved_name)
            assert pvw_ndi_ok, f"NDI preview start failed: {engine.ndi_preview_output.last_error}"

        # Test OBS Virtual Camera Output
        vcam_ok = engine.vcam_output.start(1280, 720, 30)
        print("VCam start:", vcam_ok, engine.vcam_output.device_name, engine.vcam_output.last_error)
        assert vcam_ok, f"VCam start failed: {engine.vcam_output.last_error}"

        # Test CUT, AUTO Fade, Wipe, PiP, and FTB
        engine.select_preview("ch2")
        engine.cut_to()
        assert engine.program_id == "ch2"

        engine.pip_enabled = True
        engine.pip_source_id = "ch1"
        engine.transition_style = "wipe_left"
        engine.transition_duration_ms = 250
        engine.select_preview("ch3")
        engine.trigger_auto()
        time.sleep(0.5)
        assert engine.program_id == "ch3", f"Expected program_id=ch3 after AUTO, got {engine.program_id}"

        engine.ftb_enabled = True
        time.sleep(0.4)
        pgm = engine.get_program_frame()
        assert pgm.shape == (720, 1280, 3)
        print(f"Compositor output FPS: {engine.get_output_fps():.1f}")
    finally:
        engine.stop()

    # Test NDI Input Receiver receiving frames from an NDI sender
    test_ndi_out = NDIOutput("VerifyNDIInput")
    assert test_ndi_out.start(), f"Failed to start test NDI sender: {test_ndi_out.last_error}"
    ndi_in = None
    try:
        import numpy as np

        blue_green = np.full((360, 640, 3), (35, 190, 85), dtype=np.uint8)
        for _ in range(15):
            test_ndi_out.send_frame(blue_green, 30)
            time.sleep(0.03)
        ndi_srcs = list_ndi_sources(wait_ms=1500)
        matched = next((s for s in ndi_srcs if "VerifyNDIInput" in s.name), None)
        assert matched is not None, f"Expected VerifyNDIInput in {ndi_srcs}"

        ndi_in = NDIInputSource("ndi_test", ndi_name=matched.name, ndi_url=matched.url, width=1280, height=720)
        ndi_in.start()
        for _ in range(40):
            test_ndi_out.send_frame(blue_green, 30)
            if ndi_in.get_status()[0] == "LIVE":
                break
            time.sleep(0.04)
        st, fps_val = ndi_in.get_status()
        assert st == "LIVE", f"NDIInputSource not LIVE: {st}"
        assert ndi_in.get_input_size() == (640, 360), f"Unexpected NDI input size: {ndi_in.get_input_size()}"
        rx_frame = ndi_in.get_frame()
        assert rx_frame.shape == (720, 1280, 3)
        # Verify BGR color accuracy in center pixel
        center_px = rx_frame[360, 640].tolist()
        assert abs(center_px[0] - 35) < 6 and abs(center_px[1] - 190) < 6 and abs(center_px[2] - 85) < 6, center_px
        print(f"NDIInputSource LIVE verified: {matched.name} {ndi_in.get_input_size()} center_bgr={center_px}")
    finally:
        if ndi_in is not None:
            ndi_in.stop()
        test_ndi_out.stop()

    # Test Specific Window Capture (enumeration + PrintWindow on real Win32 HWND in a clean helper)
    wins = list_windows()
    print(f"Enumerated visible windows: {len(wins)}")
    import subprocess

    win_cap_code = (
        "import sys, time; from PySide6.QtWidgets import QApplication, QLabel; "
        "from switcher.sources import WindowSource; "
        "app = QApplication(sys.argv); "
        "lbl = QLabel('WINDOW CAPTURE TEST'); lbl.setStyleSheet('background:#1e40af; color:white; font-size:20px;'); "
        "lbl.resize(360, 200); lbl.move(-2000, -2000); lbl.show(); app.processEvents(); "
        "ws = WindowSource('wtest', hwnd=int(lbl.winId()), label='TestWin', width=640, height=360); "
        "ws.start(); [app.processEvents() or time.sleep(0.05) for _ in range(15)]; st, fps = ws.get_status(); sz = ws.get_input_size(); frm = ws.get_frame(); ws.stop(); "
        "print('WIN_TEST', st, sz, frm.shape); assert st == 'LIVE' and sz[0] >= 360 and frm.shape == (360, 640, 3)"
    )
    proc = subprocess.run([sys.executable, "-c", win_cap_code], capture_output=True, text=True, timeout=15)
    print(proc.stdout.strip())
    assert proc.returncode == 0, f"WindowSource test failed: {proc.stderr}"

    # Test Qt MainWindow instantiation & UI refresh
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from switcher.ui import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.show()
    app.processEvents()
    time.sleep(0.8)
    win._refresh_ui()
    assert (win.engine.width, win.engine.height, win.engine.fps) == (1920, 1080, 30), "Expected default 1080p 30fps"
    assert win.format_combo.currentData() == (1920, 1080, 30)
    assert len(win.cards) == 5, f"Expected 5 input cards, got {len(win.cards)}"
    assert win.pip_source_combo.count() == 5, f"Expected 5 PiP source items, got {win.pip_source_combo.count()}"

    # Verify per-camera resolution selector on Iriun camera card (ch2)
    ch2_card = win.cards["ch2"]
    assert ch2_card.res_combo.isEnabled(), "Expected resolution combo enabled for camera input"
    idx_1080 = ch2_card.res_combo.findData("1920x1080")
    assert idx_1080 >= 0, "Expected 1920x1080 option in camera resolution selector"
    ch2_card.res_combo.setCurrentIndex(idx_1080)
    ch2_src = win.engine.get_source("ch2")
    for _ in range(25):
        if ch2_src.get_input_size() == (1920, 1080) or ch2_src.get_status()[0] == "NO SIGNAL":
            break
        time.sleep(0.1)
    assert ch2_src.capture_resolution == "1920x1080"
    if ch2_src.get_status()[0] == "LIVE":
        assert ch2_src.get_input_size() == (1920, 1080), f"Expected 1920x1080 input size, got {ch2_src.get_input_size()}"
        print("Per-camera resolution verified on ch2:", ch2_src.get_input_size())
    else:
        print("Per-camera resolution config verified on ch2 (camera currently busy/no signal):", ch2_src.capture_resolution)
    assert not win.cards["ch1"].res_combo.isEnabled(), "Expected resolution combo disabled for display input"

    # Verify Video File input (MP4 playback, pause/play, restart, loop) on ch4
    import tempfile
    import cv2
    import numpy as np
    from switcher.sources import VideoFileSource

    tmp_vid = os.path.join(tempfile.gettempdir(), "test_switcher_clip.mp4")
    vw = cv2.VideoWriter(tmp_vid, cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (640, 360))
    for i in range(30):
        frm = np.full((360, 640, 3), (30, (i * 8) % 255, 180), dtype=np.uint8)
        vw.write(frm)
    vw.release()
    try:
        win.cards["ch4"].set_media_file(tmp_vid)
        time.sleep(0.6)
        ch4_src = win.engine.get_source("ch4")
        assert isinstance(ch4_src, VideoFileSource), "Expected VideoFileSource on ch4"
        assert ch4_src.get_input_size() == (640, 360), f"Unexpected video size: {ch4_src.get_input_size()}"
        assert win.cards["ch4"].video_ctrl_bar.isVisible(), "Expected video playback controls visible"
        win._on_video_play_pause("ch4")
        assert ch4_src.is_paused(), "Expected video paused"
        win._on_video_restart("ch4")
        assert not ch4_src.is_paused(), "Expected video resumed on restart"
        print("VideoFileSource verified on ch4:", ch4_src.get_input_size())
    finally:
        win._apply_channel_source("ch4", {"type": "pattern", "label": "Standby 4"})
        for _ in range(10):
            try:
                if os.path.exists(tmp_vid):
                    os.remove(tmp_vid)
                break
            except PermissionError:
                time.sleep(0.1)

    win._on_card_clicked("ch5")
    assert win.engine.preview_id == "ch5", "Expected ch5 in preview"
    assert win.engine.ndi_output.active, "Expected NDI Output to auto-start in MainWindow"
    print("GUI NDI auto-start active:", win.engine.ndi_output.resolved_name)

    # Verify mouse wheel on combos (especially when green Preview tally) does not change input
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    win._on_card_clicked("ch2")
    win._refresh_ui()
    before_idx = win.cards["ch2"].combo.currentIndex()
    wheel_ev = QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(win.cards["ch2"].combo, wheel_ev)
    assert win.cards["ch2"].combo.currentIndex() == before_idx, "Scroll wheel unexpectedly changed camera combo!"
    print("Scroll wheel protection on channel combo passed!")

    # Verify selected camera/input on one channel is removed from other channels and restored when changed
    ch2_cfg = win.cards["ch2"].current_config()
    if ch2_cfg.get("type") in ("camera", "display", "ndi", "window"):
        from switcher.ui import _source_identity
        ch2_key = _source_identity(ch2_cfg)
        ch1_keys = [_source_identity(win.cards["ch1"].combo.itemData(i)) for i in range(win.cards["ch1"].combo.count())]
        assert ch2_key not in ch1_keys, f"Expected {ch2_key} excluded from ch1 dropdown while used by ch2"
        # Switch ch2 to pattern; ch2's previous input must return to ch1
        pat_idx = next(
            i for i in range(win.cards["ch2"].combo.count())
            if (win.cards["ch2"].combo.itemData(i) or {}).get("type") == "pattern"
        )
        win.cards["ch2"].combo.setCurrentIndex(pat_idx)
        app.processEvents()
        ch1_keys_after = [_source_identity(win.cards["ch1"].combo.itemData(i)) for i in range(win.cards["ch1"].combo.count())]
        assert ch2_key in ch1_keys_after, f"Expected {ch2_key} restored to ch1 dropdown after ch2 switched away"
        # Restore ch2 back
        restore_idx = next(
            i for i in range(win.cards["ch2"].combo.count())
            if _source_identity(win.cards["ch2"].combo.itemData(i)) == ch2_key
        )
        win.cards["ch2"].combo.setCurrentIndex(restore_idx)
        app.processEvents()
        print("Unique input exclusion & restoration passed!")

    # Verify adding inputs beyond 5 (IN 6, IN 7) and removing back to 5
    ch6 = win.add_input_channel()
    ch7 = win.add_input_channel()
    assert len(win.slot_ids) == 7 and len(win.cards) == 7, f"Expected 7 slots, got {len(win.slot_ids)}"
    assert win.pip_source_combo.count() == 7, f"Expected 7 PiP items, got {win.pip_source_combo.count()}"
    win._on_card_clicked(ch6)
    assert win.engine.preview_id == ch6, f"Expected {ch6} in preview"
    win.remove_input_channel(ch7)
    win.remove_input_channel(ch6)
    assert len(win.slot_ids) == 5 and len(win.cards) == 5, "Expected removal back to 5 slots"
    print("Dynamic add/remove inputs (5 -> 7 -> 5) passed!")

    # Test switching between NDI, OBS Virtual Camera, OBS Window Capture, Both, and OFF
    win.set_output_mode("obs_vcam")
    assert not win.engine.ndi_output.active and win.engine.vcam_output.active, "obs_vcam mode failed"
    win.set_output_mode("obs_window")
    assert not win.engine.ndi_output.active and not win.engine.vcam_output.active
    assert win.program_window is not None and win.program_window.isVisible(), "obs_window mode failed"
    win.set_output_mode("both")
    assert win.engine.ndi_output.active and win.engine.vcam_output.active, "both mode failed"
    win.set_output_mode("off")
    assert not win.engine.ndi_output.active and not win.engine.vcam_output.active, "off mode failed"
    print("Output mode switching (ndi / obs_vcam / obs_window / both / off) passed!")

    # Test Iriun "Looking for the phone" cat standby replacement -> plain "No Input Detected"
    import numpy as np
    from switcher.sources import _get_iriun_text_mask, _is_iriun_standby_frame, make_plain_text_frame

    plain = make_plain_text_frame(1280, 720, "No Input Detected")
    assert plain.shape == (720, 1280, 3) and plain[0, 0].max() == 0 and not _is_iriun_standby_frame(plain)
    fake_iriun = np.zeros((720, 1280, 3), dtype=np.uint8)
    mask = _get_iriun_text_mask()
    fake_iriun[360 + 3 : 360 + 16, 640 - 69 : 640 + 69][mask] = (255, 255, 255)
    assert _is_iriun_standby_frame(fake_iriun), "Expected Iriun standby detector to match text mask"
    print("Iriun standby replacement ('No Input Detected') passed!")

    # Verify renameable camera label (PVW/PGM/IN badge + PiP combo + hotkey pause + clean reset)
    win._on_card_clicked("ch2")
    win.cards["ch2"].label_edit.focus_changed.emit(True)
    assert all(not sc.isEnabled() for sc in win._hotkeys), "Expected hotkeys paused while renaming label"
    win.cards["ch2"].label_edit.setText("Kamera Mimbar")
    win.cards["ch2"].label_edit.focus_changed.emit(False)
    assert all(sc.isEnabled() for sc in win._hotkeys), "Expected hotkeys re-enabled after renaming"
    win._refresh_ui()
    assert win.engine.get_source("ch2").label == "Kamera Mimbar"
    assert win.pvw_canvas._badge_text == "PVW: Kamera Mimbar"
    assert win.pip_source_combo.itemText(1) == "PiP: IN 2 (Kamera Mimbar)"
    win.cards["ch2"].label_edit.setText("")
    win._refresh_ui()
    assert win.engine.get_source("ch2").label != "Kamera Mimbar"
    print("Renameable camera label & hotkey protection passed!")

    app.processEvents()
    win._refresh_ui()
    min_sz = win.minimumSizeHint()
    print(f"Window size={win.width()}x{win.height()}, minSizeHint={min_sz.width()}x{min_sz.height()}")
    assert min_sz.width() <= win.width(), f"Layout overflows horizontally: min {min_sz.width()} > {win.width()}"
    assert min_sz.height() <= win.height(), f"Layout overflows vertically: min {min_sz.height()} > {win.height()}"
    win.close()
    app.processEvents()
    print("GUI smoke test passed!")


if __name__ == "__main__":
    test_pipeline()
