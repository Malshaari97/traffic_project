"""
test_system.py
==============
Automated system test script.

Tests every subsystem independently so you can diagnose problems
before running the full pipeline.

Run:
    python test_system.py
    python test_system.py --skip-camera   (if no camera / video)
    python test_system.py --verbose
"""

import argparse
import sys
import os
import time
import traceback
import numpy as np

# ── colour output helpers ─────────────────────────────────────────────────────
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

PASS = f"{GREEN}[PASS]{RESET}"
FAIL = f"{RED}[FAIL]{RESET}"
SKIP = f"{YELLOW}[SKIP]{RESET}"
INFO = f"{CYAN}[INFO]{RESET}"


def banner(text: str):
    width = 60
    print(f"\n{BOLD}{'═' * width}")
    print(f"  {text}")
    print(f"{'═' * width}{RESET}")


def ok(msg: str):
    print(f"  {PASS} {msg}")


def fail(msg: str, exc: Exception = None):
    print(f"  {FAIL} {msg}")
    if exc and args.verbose:
        traceback.print_exc()


def skip(msg: str):
    print(f"  {SKIP} {msg}")


def info(msg: str):
    print(f"  {INFO} {msg}")


results = {"passed": 0, "failed": 0, "skipped": 0}


def check(name: str, fn, skip_condition: bool = False, skip_reason: str = ""):
    if skip_condition:
        skip(f"{name} – {skip_reason}")
        results["skipped"] += 1
        return False
    try:
        fn()
        ok(name)
        results["passed"] += 1
        return True
    except Exception as exc:
        fail(name, exc)
        if args.verbose:
            traceback.print_exc()
        results["failed"] += 1
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_python_version():
    major, minor = sys.version_info[:2]
    assert major == 3 and minor >= 11, \
        f"Python 3.11+ required, got {major}.{minor}"
    info(f"Python {major}.{minor}.{sys.version_info[2]}")


def test_numpy():
    arr = np.zeros((640, 640, 3), dtype=np.uint8)
    assert arr.shape == (640, 640, 3)


def test_opencv():
    import cv2
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (90, 90), (0, 255, 0), 2)
    assert img[50, 10, 1] == 255
    info(f"OpenCV {cv2.__version__}")


def test_ultralytics():
    from ultralytics import YOLO
    info("ultralytics imported OK")


def test_config():
    import config
    assert hasattr(config, "VIDEO_SOURCE_MODE")
    assert hasattr(config, "YOLO_CONFIDENCE")
    assert hasattr(config, "CONGESTION_LOW_MAX")
    info(f"source_mode={config.VIDEO_SOURCE_MODE}, conf={config.YOLO_CONFIDENCE}")


def test_utils():
    from utils import FPSCounter, RateCalculator, centroid, crossed_line
    # centroid
    assert centroid([10, 20, 30, 40]) == (20, 30)
    # crossing
    assert crossed_line(40, 60, 50) == "in"
    assert crossed_line(60, 40, 50) == "out"
    assert crossed_line(10, 20, 50) is None
    # FPS counter
    fps = FPSCounter(10)
    for _ in range(5):
        time.sleep(0.01)
        fps.tick()
    # rate calculator
    rc = RateCalculator(60)
    rc.add_event(5)
    assert rc.rate_per_minute() > 0


def test_tracker():
    from tracker import CentroidTracker, LineCrossingCounter
    tracker = CentroidTracker(max_disappeared=5, max_distance=50)
    dets = [
        {"bbox": [10, 10, 50, 50], "class_name": "car",   "confidence": 0.9},
        {"bbox": [60, 60, 100, 100], "class_name": "truck", "confidence": 0.8},
    ]
    tracks = tracker.update(dets)
    assert len(tracks) == 2

    # second frame – same positions (should match)
    tracks2 = tracker.update(dets)
    assert len(tracks2) == 2
    ids_first  = set(tracks.keys())
    ids_second = set(tracks2.keys())
    assert ids_first == ids_second, "Track IDs should be stable across frames"

    # line crossing
    counter = LineCrossingCounter(CentroidTracker(), line_y=50)
    dets_below = [{"bbox": [0, 60, 40, 100], "class_name": "car", "confidence": 0.9}]
    counter.update([{"bbox": [0, 10, 40, 40], "class_name": "car", "confidence": 0.9}])
    counter.update(dets_below)
    assert counter.count_in == 1, f"Expected 1 IN crossing, got {counter.count_in}"


def test_congestion():
    from congestion import CongestionAnalyzer
    analyzer = CongestionAnalyzer(road_capacity=50)

    # LOW
    state = analyzer.update(5, 2, 1, 25.0, 2, 1)
    assert state.level == "LOW", f"Expected LOW, got {state.level}"
    assert 0 <= state.density <= 1.0

    # MEDIUM
    state = analyzer.update(18, 10, 5, 20.0)
    assert state.level == "MEDIUM", f"Expected MEDIUM, got {state.level}"

    # HIGH
    state = analyzer.update(40, 30, 10, 15.0)
    assert state.level == "HIGH", f"Expected HIGH, got {state.level}"

    info(f"LOW/MEDIUM/HIGH thresholds verified")


def test_yolo_detector():
    """Load YOLO and run inference on a black dummy frame."""
    from yolo_detector import YOLODetector
    import config

    # Check model path or allow auto-download
    detector = YOLODetector(
        model_path  = config.MODEL_PATH,
        confidence  = 0.40,
        device      = "cpu",
    )
    # Dummy frame (no vehicles expected)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    dets  = detector.detect(frame)
    assert isinstance(dets, list)
    info(f"YOLO inference OK – {len(dets)} detections on black frame")


def test_dashboard():
    from dashboard import Dashboard
    from congestion import CongestionState
    import config

    dash  = Dashboard(alpha=0.7)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    state = CongestionState(
        level="HIGH", vehicle_count=30,
        density=0.6, fps=24.5,
        rate_in=12.3, rate_out=8.1,
        color=config.COLOR_HIGH,
    )
    result = dash.render(frame, state)
    assert result is not None
    info("Dashboard rendered without error")


def test_logger():
    import tempfile, csv
    from logger import TrafficLogger
    from congestion import CongestionState
    import config

    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as f:
        tmp_path = f.name

    logger = TrafficLogger(path=tmp_path, interval_seconds=0.1)
    logger.start()

    state = CongestionState(level="LOW", vehicle_count=5, fps=25.0)
    logger.log(state)
    time.sleep(0.3)   # let background thread write

    logger.stop()

    with open(tmp_path, newline="") as f:
        rows = list(csv.DictReader(f))
    os.unlink(tmp_path)
    assert len(rows) >= 1, "Expected at least one CSV row"
    assert rows[0]["level"] == "LOW"
    info(f"CSV logger wrote {len(rows)} row(s)")


def test_esp32_sender_http_fail():
    """Sender should gracefully fail when ESP32 is not reachable."""
    from esp32_sender import ESP32Sender

    sender = ESP32Sender(use_serial=False, ip="127.0.0.1",
                         port=19999, send_interval=0.1)
    sender.start()
    sender.send("HIGH")
    time.sleep(0.5)   # let it attempt and fail silently
    sender.stop()
    info("HTTP sender handled unreachable host gracefully")


def test_sumo_null_controller():
    from sumo_controller import NullSUMOController
    ctrl = NullSUMOController()
    assert not ctrl.start()
    assert not ctrl.is_connected()
    ctrl.sync(10)
    ctrl.step()
    state = ctrl.read_state()
    assert isinstance(state, dict)
    info("NullSUMOController works as expected")


def test_frame_source_file(video_path: str):
    from utils import FrameSource

    src = FrameSource(video_path, queue_size=2)
    src.start()
    time.sleep(0.5)

    ok_count = 0
    for _ in range(5):
        ret, frame = src.read()
        if ret and frame is not None:
            ok_count += 1

    src.stop()
    assert ok_count > 0, f"Could not read frames from {video_path}"
    info(f"FrameSource read {ok_count} frames from {video_path}")


def test_frame_source_webcam():
    from utils import FrameSource
    import config

    src = FrameSource(config.WEBCAM_INDEX, queue_size=2)
    src.start()
    time.sleep(1.0)

    ret, frame = src.read()
    src.stop()
    assert ret and frame is not None, "Webcam frame read failed"
    info(f"Webcam frame read OK: {frame.shape}")


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def parse():
    p = argparse.ArgumentParser(description="Traffic Monitor system test")
    p.add_argument("--skip-camera",  action="store_true",
                   help="Skip webcam / video file tests")
    p.add_argument("--skip-yolo",    action="store_true",
                   help="Skip YOLO model load test (needs internet or model file)")
    p.add_argument("--video",        default=None,
                   help="Path to test video file")
    p.add_argument("--verbose", "-v", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    args = parse()

    banner("Traffic Monitor – System Self-Test")

    # ── Environment ────────────────────────────────────────────────────────
    banner("1 · Python Environment")
    check("Python 3.11+",   test_python_version)
    check("NumPy",          test_numpy)
    check("OpenCV",         test_opencv)
    check("ultralytics",    test_ultralytics,
          skip_condition=args.skip_yolo,
          skip_reason="--skip-yolo")

    # ── Project modules ────────────────────────────────────────────────────
    banner("2 · Project Modules")
    check("config.py",      test_config)
    check("utils.py",       test_utils)
    check("tracker.py",     test_tracker)
    check("congestion.py",  test_congestion)
    check("dashboard.py",   test_dashboard)
    check("logger.py",      test_logger)

    # ── YOLO ───────────────────────────────────────────────────────────────
    banner("3 · YOLO Detection")
    check("YOLODetector (CPU)",   test_yolo_detector,
          skip_condition=args.skip_yolo,
          skip_reason="--skip-yolo")

    # ── I/O ────────────────────────────────────────────────────────────────
    banner("4 · I/O & Networking")
    check("ESP32Sender (offline graceful fail)", test_esp32_sender_http_fail)
    check("NullSUMOController",                 test_sumo_null_controller)

    # ── Video sources ──────────────────────────────────────────────────────
    banner("5 · Video Sources")

    video_path = args.video or "videos/traffic.mp4"
    video_exists = os.path.isfile(video_path)

    check("FrameSource – video file",
          lambda: test_frame_source_file(video_path),
          skip_condition=args.skip_camera or not video_exists,
          skip_reason="no video file (place one at videos/traffic.mp4)")

    check("FrameSource – webcam",
          test_frame_source_webcam,
          skip_condition=args.skip_camera,
          skip_reason="--skip-camera")

    # ── Summary ────────────────────────────────────────────────────────────
    banner("Test Summary")
    total = sum(results.values())
    print(f"  Passed:  {GREEN}{results['passed']}{RESET} / {total}")
    print(f"  Failed:  {RED}{results['failed']}{RESET} / {total}")
    print(f"  Skipped: {YELLOW}{results['skipped']}{RESET} / {total}")

    if results["failed"] == 0:
        print(f"\n  {GREEN}{BOLD}All tests passed! System is ready.{RESET}")
        print(f"  Run:  python main.py --no-sumo --no-esp32\n")
    else:
        print(f"\n  {RED}{BOLD}{results['failed']} test(s) failed.{RESET}")
        print("  Fix the errors above, then re-run this script.\n")
        sys.exit(1)
