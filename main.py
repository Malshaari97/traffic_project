"""
main.py
=======
Real-Time Traffic Congestion Detection System
─────────────────────────────────────────────
Entry point.  Orchestrates:
  - Video capture (file / webcam / ESP32-CAM)
  - YOLOv8 vehicle detection
  - ByteTrack or centroid tracking + line-crossing counting
  - Congestion analysis
  - OpenCV dashboard overlay
  - SUMO TraCI synchronization  (optional)
  - ESP32 state transmission    (optional)
  - CSV + console logging

Run:
    python main.py                          # uses config.py defaults
    python main.py --source file            # force file mode
    python main.py --source webcam
    python main.py --source esp32
    python main.py --no-sumo --no-esp32     # detection only
    python main.py --help
"""

import argparse
import logging
import signal
import sys
import time
import cv2
import numpy as np

import config
from logger        import setup_logging, TrafficLogger
from utils         import FrameSource, FPSCounter, resize_keep_aspect
from yolo_detector import YOLODetector
from tracker       import CentroidTracker, LineCrossingCounter
from congestion    import CongestionAnalyzer
from dashboard     import Dashboard
from esp32_sender  import ESP32Sender
from sumo_controller import CrossingBatch, create_sumo_controller


# ──────────────────────────────────────────────────────────────────────────────
# Argument parsing
# ──────────────────────────────────────────────────────────────────────────────

def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Real-Time Traffic Congestion Detection – YOLO + SUMO + ESP32"
    )
    parser.add_argument(
        "--source",
        choices=["file", "webcam", "esp32"],
        default=None,
        help="Video source override (default: from config.py)",
    )
    parser.add_argument(
        "--video",
        default=None,
        help="Path to video file (overrides config VIDEO_PATH)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Path to YOLO model .pt file",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=None,
        help="YOLO confidence threshold (0-1)",
    )
    parser.add_argument(
        "--device",
        default=None,
        help="Inference device: 'cpu', 'cuda', '0'",
    )
    parser.add_argument(
        "--no-sumo",
        action="store_true",
        help="Disable SUMO integration",
    )
    parser.add_argument(
        "--no-esp32",
        action="store_true",
        help="Disable ESP32 sender",
    )
    parser.add_argument(
        "--no-dashboard",
        action="store_true",
        help="Disable OpenCV dashboard overlay",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="No display – run in headless mode (implies --no-dashboard)",
    )
    parser.add_argument(
        "--log-level",
        default=config.LOG_LEVEL,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Console log verbosity",
    )
    parser.add_argument(
        "--esp32-url",
        default=None,
        help="ESP32-CAM stream URL (overrides config)",
    )
    parser.add_argument("--tracker", choices=["bytetrack", "centroid"], default="bytetrack")
    return parser.parse_args(argv)


# ──────────────────────────────────────────────────────────────────────────────
# Video source factory
# ──────────────────────────────────────────────────────────────────────────────

def build_source(args) -> FrameSource:
    mode = args.source or config.VIDEO_SOURCE_MODE

    if mode == "webcam":
        source = config.WEBCAM_INDEX
        logging.getLogger(__name__).info("Source: webcam index %d", source)
    elif mode == "esp32":
        source = args.esp32_url or config.ESP32_STREAM_URL
        logging.getLogger(__name__).info("Source: ESP32-CAM stream %s", source)
    else:  # "file" (default)
        source = args.video or config.VIDEO_PATH
        logging.getLogger(__name__).info("Source: video file %s", source)

    return FrameSource(
        source      = source,
        queue_size  = config.FRAME_QUEUE_SIZE,
        reconnect_delay = 3.0,
    )


# ──────────────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────────────

class TrafficMonitor:
    """Ties all subsystems together and runs the main processing loop."""

    def __init__(self, args, panel=None):
        self.panel = panel
        self.closed = False
        self._args        = args
        self._running     = False
        self._log         = logging.getLogger(self.__class__.__name__)

        confidence = args.conf if args.conf is not None else config.YOLO_CONFIDENCE
        self.use_sumo = config.SUMO_ENABLED and not args.no_sumo

        show_dashboard   = config.SHOW_DASHBOARD and not args.no_dashboard \
                           and not args.headless

        # ── subsystems ────────────────────────────────────────────────────
        self._source     = build_source(args)
        self._detector = YOLODetector(model_path=args.model or config.MODEL_PATH,
                                      device=args.device or config.YOLO_DEVICE,
                                      confidence=confidence)
        self._tracker_inner = CentroidTracker(
            max_disappeared = config.MAX_DISAPPEARED,
            max_distance    = config.MAX_DISTANCE,
        )
        if args.tracker == "bytetrack":
            from byte_tracker import ByteTracker
            self._tracker_inner = ByteTracker(confidence)
            self._detector.confidence = self._tracker_inner.low
        # line_y will be set on first frame
        self._counter: LineCrossingCounter = None  # type: ignore
        self._line_y    = None

        self._analyzer  = CongestionAnalyzer()
        self._dashboard = Dashboard() if show_dashboard else None
        self._csv_log   = TrafficLogger()

        self._sumo      = create_sumo_controller()

        self._esp32_enabled = not args.no_esp32
        if self._esp32_enabled:
            self._sender = ESP32Sender()
            if self._dashboard:
                self._sender.on_success = lambda: self._dashboard.set_esp32_status(True)
                self._sender.on_failure = lambda: self._dashboard.set_esp32_status(False)
        else:
            self._sender = None

        self._fps_counter  = FPSCounter(window=30)
        self._frame_idx    = 0
        self._batch = CrossingBatch(config.SUMO_SYNC_INTERVAL)
        self._prev_in      = 0
        self._prev_out     = 0

        # graceful shutdown on Ctrl-C
        if panel is None:
            signal.signal(signal.SIGINT, self._signal_handler)
            signal.signal(signal.SIGTERM, self._signal_handler)

    # ── startup ───────────────────────────────────────────────────────────────

    def start(self):
        self._log.info("=== Traffic Monitor Starting ===")
        self._source.start()
        self._csv_log.start()

        if self.use_sumo:
            if self.panel:
                from pathlib import Path
                import shutil
                import tempfile
                cfg = Path(config.SUMO_CFG)
                self._map_copy = tempfile.TemporaryDirectory()
                folder = Path(self._map_copy.name) / "map"
                shutil.copytree(cfg.parent, folder)
                self._sumo._cfg_path = str(folder / cfg.name)
                self._sumo._binary = "sumo"
            ok = self._sumo.start()
            if self.panel and not ok:
                raise RuntimeError("SUMO unavailable. Check SUMO and TraCI or disable simulation.")
            if self._dashboard:
                self._dashboard.set_sumo_status(ok)

        if self._sender:
            self._sender.start()

        self._running = True
        self._main_loop()

    def stop(self):
        if self.closed:
            return
        self.closed = True
        self._log.info("Shutting down …")
        self._running = False
        self._source.stop()
        self._csv_log.stop()
        if self._sumo.is_connected() and self._batch.flush(self._sumo):
            self._sumo.step()
        self._sumo.stop()
        if hasattr(self, "_map_copy"):
            self._map_copy.cleanup()
        if self._sender:
            self._sender.stop()
        if not self._args.headless:
            cv2.destroyAllWindows()
        self._log.info("=== Traffic Monitor Stopped ===")

    # ── main loop ─────────────────────────────────────────────────────────────

    def _main_loop(self):
        self._log.info("Main loop running. Press Q to quit.")
        while self._running and not (self.panel and self.panel.cancel.is_set()):
            ok, frame = self._source.read()
            if not ok:
                if self._source.finished:
                    break
                if self.panel:
                    self.panel.waiting()
                if not self._source.is_connected():
                    self._log.warning("Source disconnected – waiting …")
                    time.sleep(1.0)
                continue

            self._frame_idx += 1
            fps = self._fps_counter.tick()

            # ── initialise line counter on first frame ─────────────────────
            if self._line_y is None:
                h, w = frame.shape[:2]
                self._line_y = int(h * config.COUNT_LINE_Y_RATIO)
                self._counter = LineCrossingCounter(self._tracker_inner, self._line_y)
                self._log.info("Counting line set at y=%d (frame %dx%d)", self._line_y, w, h)

            # ── frame skip (FPS optimisation) ──────────────────────────────
            run_detection = (self._frame_idx % max(1, config.FRAME_SKIP + 1) == 0)

            if run_detection:
                detections = self._detector.detect(frame)
                tracks     = self._counter.update(detections)
            else:
                detections = []
                tracks     = self._counter.tracker._tracks

            # ── count crossing events this frame ───────────────────────────
            new_in  = max(self._counter.count_in  - self._prev_in,  0)
            new_out = max(self._counter.count_out - self._prev_out, 0)
            self._prev_in  = self._counter.count_in
            self._prev_out = self._counter.count_out

            # ── congestion analysis ────────────────────────────────────────
            active_count = len(self._counter.get_active_tracks())
            state = self._analyzer.update(
                vehicle_count = active_count,
                count_in      = self._counter.count_in,
                count_out     = self._counter.count_out,
                fps           = fps,
                new_in        = new_in,
                new_out       = new_out,
            )

            simulation = {}
            if self.use_sumo and self._sumo.is_connected():
                if self._batch.update(self._sumo, self._frame_idx, new_in, new_out):
                    self._sumo.adapt_traffic_lights_to_congestion(state.level)
                self._sumo.step()
                if self._sumo.is_connected():
                    simulation = self._sumo.read_state()

            self._csv_log.log(state, simulation)

            # ── ESP32 send ─────────────────────────────────────────────────
            if self._sender:
                self._sender.send(state.level)

            if self.panel:
                self._detector.draw_detections(frame, detections, tracks, self._line_y)
                self.panel.publish(state, simulation, frame, self._source.media_time)

            # ── drawing ────────────────────────────────────────────────────
            if self._dashboard is not None or not self._args.headless:
                if run_detection:
                    self._detector.draw_detections(
                        frame, detections, tracks, self._line_y
                    )
                if self._dashboard:
                    self._dashboard.render(frame, state)
                    # sparkline of vehicle count history
                    count_hist = [s.vehicle_count
                                  for s in self._analyzer.recent_snapshots(80)]
                    self._dashboard.render_sparkline(frame, count_hist,
                                                     "Vehicles", state.color)

                frame = resize_keep_aspect(frame, 1280, 720)
                cv2.imshow(config.WINDOW_NAME, frame)

                key = cv2.waitKey(1) & 0xFF
                if key == ord("q") or key == 27:   # Q or Esc
                    self._log.info("User requested quit.")
                    break
                elif key == ord("s"):
                    ts = time.strftime("%Y%m%d_%H%M%S")
                    fname = f"snapshot_{ts}.jpg"
                    cv2.imwrite(fname, frame)
                    self._log.info("Snapshot saved: %s", fname)

        self.stop()

    # ── signal handler ────────────────────────────────────────────────────────

    def _signal_handler(self, signum, frame_):
        self._log.info("Signal %d received – shutting down.", signum)
        self._running = False


# ──────────────────────────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    args = parse_args()
    setup_logging(args.log_level)

    monitor = TrafficMonitor(args)
    try:
        monitor.start()
    except KeyboardInterrupt:
        monitor.stop()
    except Exception as exc:
        logging.getLogger("main").exception("Unexpected error: %s", exc)
        monitor.stop()
        sys.exit(1)
