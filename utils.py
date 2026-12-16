"""
utils.py
========
Shared utility functions used across the traffic monitoring system.
"""

import cv2
import time
import threading
import queue
import numpy as np
import logging
from typing import Tuple, List, Optional

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Frame Source – supports file, webcam and ESP32-CAM with auto-reconnect
# ──────────────────────────────────────────────────────────────────────────────

class FrameSource:
    """
    Thread-safe video source that reads frames in a background thread.
    Supports:
      - local video file
      - webcam index
      - ESP32-CAM MJPEG stream (with automatic reconnection)
    """

    def __init__(self, source, queue_size: int = 4, reconnect_delay: float = 3.0):
        """
        Parameters
        ----------
        source        : str | int  path/URL or webcam index
        queue_size    : int        how many frames to buffer
        reconnect_delay: float     seconds to wait before reconnecting
        """
        self.source          = source
        self.file_mode = isinstance(source, str) and "://" not in source
        self.finished = False
        self.media_time = None
        self.reconnect_delay = reconnect_delay
        self._queue          = queue.Queue(maxsize=queue_size)
        self._stop_event     = threading.Event()
        self._cap            = None
        self._thread         = None
        self._frame_count    = 0
        self._connected      = False
        self._lock           = threading.Lock()

    # ── public API ────────────────────────────────────────────────────────────

    def start(self):
        """Open the source and start the background reader thread."""
        if not self._open_source() and self.file_mode:
            raise ValueError("Cannot open the video. Check its format and path.")
        if self.file_mode:
            return self
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()
        logger.info("FrameSource started: %s", self.source)
        return self

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Return (success, frame) – blocks briefly if queue is empty."""
        if self.file_mode:
            ok, frame = self._cap.read()
            self.finished = not ok
            fps = self._cap.get(cv2.CAP_PROP_FPS)
            if ok and fps > 0:
                self.media_time = self._frame_count / fps
                self._frame_count += 1
            return ok, frame
        try:
            frame = self._queue.get(timeout=1.0)
            return True, frame
        except queue.Empty:
            return False, None

    def is_connected(self) -> bool:
        return self._connected

    def stop(self):
        """Signal the reader thread to stop and release the capture."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._release()
        logger.info("FrameSource stopped.")

    @property
    def frame_count(self) -> int:
        return self._frame_count

    # ── private helpers ───────────────────────────────────────────────────────

    def _open_source(self) -> bool:
        with self._lock:
            if self._cap is not None:
                self._cap.release()
            self._cap = cv2.VideoCapture(self.source)
            if not self._cap.isOpened():
                logger.warning("Cannot open source: %s", self.source)
                self._connected = False
                return False
            # tuning for low-latency ESP32 streams
            if isinstance(self.source, str) and self.source.startswith("http"):
                self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self._connected = True
            logger.info("Source opened: %s", self.source)
            return True

    def _reader_loop(self):
        while not self._stop_event.is_set():
            with self._lock:
                cap = self._cap
            if cap is None or not cap.isOpened():
                if self._stop_event.wait(self.reconnect_delay):
                    break
                self._open_source()
                continue

            ret, frame = cap.read()
            if not ret:
                logger.warning("Frame read failed – reconnecting …")
                self._connected = False
                if self._stop_event.wait(self.reconnect_delay):
                    break
                self._open_source()
                continue

            self._connected = True
            self._frame_count += 1

            # drop oldest frame if queue is full (keep latency low)
            if self._queue.full():
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
            self._queue.put(frame)

    def _release(self):
        with self._lock:
            if self._cap is not None:
                self._cap.release()
                self._cap = None


# ──────────────────────────────────────────────────────────────────────────────
# FPS Counter
# ──────────────────────────────────────────────────────────────────────────────

class FPSCounter:
    """Rolling-average FPS counter."""

    def __init__(self, window: int = 30):
        self._window    = window
        self._times: List[float] = []
        self._last_tick = time.time()

    def tick(self) -> float:
        """Call once per frame; returns current FPS."""
        now = time.time()
        self._times.append(now - self._last_tick)
        self._last_tick = now
        if len(self._times) > self._window:
            self._times.pop(0)
        avg = sum(self._times) / len(self._times)
        return 1.0 / avg if avg > 0 else 0.0


# ──────────────────────────────────────────────────────────────────────────────
# Rate Calculator  (vehicles per minute)
# ──────────────────────────────────────────────────────────────────────────────

class RateCalculator:
    """
    Counts events in a sliding time window and computes
    the rate (events per minute).
    """

    def __init__(self, window_seconds: float = 60.0):
        self._window   = window_seconds
        self._events: List[float] = []

    def add_event(self, count: int = 1):
        now = time.time()
        for _ in range(count):
            self._events.append(now)
        self._prune()

    def rate_per_minute(self) -> float:
        self._prune()
        if not self._events:
            return 0.0
        elapsed = max(time.time() - self._events[0], 1e-6)
        return len(self._events) / elapsed * 60.0

    def _prune(self):
        cutoff = time.time() - self._window
        self._events = [t for t in self._events if t >= cutoff]


# ──────────────────────────────────────────────────────────────────────────────
# Geometry helpers
# ──────────────────────────────────────────────────────────────────────────────

def centroid(bbox) -> Tuple[int, int]:
    """Return (cx, cy) integer centroid of a bounding box [x1,y1,x2,y2]."""
    x1, y1, x2, y2 = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
    return (x1 + x2) // 2, (y1 + y2) // 2


def crossed_line(prev_y: int, curr_y: int, line_y: int) -> Optional[str]:
    """
    Determine if a centroid crossed a horizontal line.

    Returns
    -------
    "in"  – crossed downward  (top → bottom, vehicle entering)
    "out" – crossed upward    (bottom → top, vehicle leaving)
    None  – no crossing
    """
    if prev_y < line_y <= curr_y:
        return "in"
    if prev_y >= line_y > curr_y:
        return "out"
    return None


def draw_rounded_rect(img, pt1, pt2, color, radius=8, thickness=-1, alpha=1.0):
    """Draw a filled rounded rectangle (optionally semi-transparent)."""
    x1, y1 = pt1
    x2, y2 = pt2
    overlay = img.copy()
    cv2.rectangle(overlay, (x1 + radius, y1), (x2 - radius, y2), color, thickness)
    cv2.rectangle(overlay, (x1, y1 + radius), (x2, y2 - radius), color, thickness)
    for cx, cy in [(x1+radius, y1+radius), (x2-radius, y1+radius),
                   (x1+radius, y2-radius), (x2-radius, y2-radius)]:
        cv2.circle(overlay, (cx, cy), radius, color, thickness)
    if alpha < 1.0:
        cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0, img)
    else:
        img[:] = overlay


def put_text_shadow(img, text, pos, font_scale=0.6, color=(255,255,255),
                    thickness=1, shadow_color=(0,0,0)):
    """Draw text with a drop shadow for readability on any background."""
    x, y = pos
    cv2.putText(img, text, (x+1, y+1), cv2.FONT_HERSHEY_SIMPLEX,
                font_scale, shadow_color, thickness + 1, cv2.LINE_AA)
    cv2.putText(img, text, (x, y),   cv2.FONT_HERSHEY_SIMPLEX,
                font_scale, color,        thickness,     cv2.LINE_AA)


def resize_keep_aspect(frame: np.ndarray, max_width: int = 1280,
                        max_height: int = 720) -> np.ndarray:
    """Resize frame while preserving aspect ratio."""
    h, w = frame.shape[:2]
    scale = min(max_width / w, max_height / h, 1.0)
    if scale < 1.0:
        new_w, new_h = int(w * scale), int(h * scale)
        frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    return frame
