"""
logger.py
=========
Structured logging system for the traffic monitoring project.

Writes:
  - timestamped CSV rows  →  logs/traffic_v2.csv
  - human-readable console output via Python logging
  - optional periodic summary to console
"""

import csv
import os
import time
import logging
import threading
from pathlib import Path
from typing import Optional

import config
from congestion import CongestionState


# ──────────────────────────────────────────────────────────────────────────────
# Console / file logging setup
# ──────────────────────────────────────────────────────────────────────────────

def setup_logging(level: str = config.LOG_LEVEL) -> None:
    """
    Configure the root logger.
    Call once at application start (main.py does this automatically).
    """
    numeric = getattr(logging, level.upper(), logging.INFO)
    fmt     = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    handlers = [logging.StreamHandler()]

    # also log to file
    log_dir = Path(config.LOG_PATH).parent
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(fmt, datefmt))
    handlers.append(file_handler)

    logging.basicConfig(level=numeric, format=fmt, datefmt=datefmt,
                        handlers=handlers)


# ──────────────────────────────────────────────────────────────────────────────
# CSV Traffic Logger
# ──────────────────────────────────────────────────────────────────────────────

CSV_HEADERS = [
    "timestamp",
    "elapsed_s",
    "vehicle_count",
    "density_pct",
    "congestion_index",
    "level",
    "count_in",
    "count_out",
    "rate_in_per_min",
    "rate_out_per_min",
    "fps",
    "avg_wait_s",
    "sumo_edge_count",
    "sumo_edge_veh_km",
    "sumo_edge_speed_mps",
    "sumo_edge_wait_s",
]


class TrafficLogger:
    """
    Thread-safe CSV logger with configurable write interval.

    Usage
    -----
    logger = TrafficLogger()
    logger.start()
    ...
    logger.log(state)   # call from any thread
    ...
    logger.stop()
    """

    def __init__(
        self,
        path:             str   = config.LOG_PATH,
        interval_seconds: float = config.LOG_INTERVAL_SECONDS,
    ):
        self._path     = Path(path)
        self._interval = interval_seconds
        self._lock     = threading.Lock()
        self._pending = None
        self._stop     = threading.Event()
        self._thread   = None
        self._start_t  = time.time()
        self._row_count = 0
        self._log       = logging.getLogger(__name__)

        # ensure directory and write CSV header if file is new
        self._path.parent.mkdir(parents=True, exist_ok=True)
        write_header = not self._path.exists() or self._path.stat().st_size == 0
        self._file = open(self._path, "a", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._file, fieldnames=CSV_HEADERS)
        if write_header:
            self._writer.writeheader()
            self._file.flush()

    # ── public API ────────────────────────────────────────────────────────────

    def start(self):
        """Start the background writer thread."""
        self._thread = threading.Thread(target=self._writer_loop, daemon=True,
                                        name="TrafficLogger")
        self._thread.start()
        self._log.info("TrafficLogger started → %s (interval=%ds)",
                       self._path, int(self._interval))

    def log(self, state: CongestionState, simulation=None):
        """Queue the latest state for writing (non-blocking)."""
        with self._lock:
            self._pending = (state, dict(simulation or {}))

    def stop(self):
        """Flush and stop the writer."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        self._flush_pending()
        self._file.flush()
        self._file.close()
        self._log.info("TrafficLogger stopped. %d rows written.", self._row_count)

    # ── private ───────────────────────────────────────────────────────────────

    def _writer_loop(self):
        while not self._stop.is_set():
            time.sleep(self._interval)
            self._flush_pending()

    def _flush_pending(self):
        with self._lock:
            pending = self._pending
            self._pending = None

        if pending is None:
            return

        state, simulation = pending
        row = {
            "sumo_edge_count": simulation.get("edge_count"),
            "sumo_edge_veh_km": simulation.get("density"),
            "sumo_edge_speed_mps": simulation.get("edge_speed_mps"),
            "sumo_edge_wait_s": simulation.get("edge_wait_s"),
            "timestamp":        time.strftime("%Y-%m-%d %H:%M:%S",
                                               time.localtime(state.timestamp)),
            "elapsed_s":        f"{state.timestamp - self._start_t:.1f}",
            "vehicle_count":    state.vehicle_count,
            "density_pct":      f"{state.density * 100:.1f}",
            "congestion_index": f"{state.congestion_index:.3f}",
            "level":            state.level,
            "count_in":         state.count_in,
            "count_out":        state.count_out,
            "rate_in_per_min":  f"{state.rate_in:.2f}",
            "rate_out_per_min": f"{state.rate_out:.2f}",
            "fps":              f"{state.fps:.1f}",
            "avg_wait_s":       f"{state.avg_wait_time:.1f}",
        }

        try:
            self._writer.writerow(row)
            self._file.flush()
            self._row_count += 1

            if config.LOG_CONSOLE:
                self._log.info(
                    "LOG | count=%d | level=%-6s | density=%.0f%% | "
                    "in=%d out=%d | fps=%.1f",
                    state.vehicle_count, state.level,
                    state.density * 100,
                    state.count_in, state.count_out, state.fps,
                )
        except Exception as exc:
            self._log.error("CSV write error: %s", exc)
