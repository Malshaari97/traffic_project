"""
congestion.py
=============
Traffic congestion analysis engine.

Calculates:
  - Vehicle density (occupancy ratio)
  - Congestion index
  - Congestion level  (LOW | MEDIUM | HIGH)
  - Vehicles per minute (in / out / net)
  - Average waiting time estimate

Exposes a CongestionAnalyzer class that keeps a rolling history
of measurements and can be queried at any time.
"""

import time
import math
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional

import config

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Constants / thresholds (mirror config for easy override in tests)
# ──────────────────────────────────────────────────────────────────────────────
LOW_MAX_VEHICLES  = config.CONGESTION_LOW_MAX
MED_MAX_VEHICLES  = config.CONGESTION_MED_MAX
LOW_MAX_DENSITY   = config.DENSITY_LOW_MAX
MED_MAX_DENSITY   = config.DENSITY_MED_MAX
ROAD_CAPACITY     = config.ROAD_CAPACITY


# ──────────────────────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class TrafficSnapshot:
    """A single point-in-time measurement."""
    timestamp:        float
    vehicle_count:    int
    density:          float          # 0.0 – 1.0
    congestion_index: float
    level:            str            # "LOW" | "MEDIUM" | "HIGH"
    count_in:         int
    count_out:        int
    rate_in:          float          # vehicles / minute
    rate_out:         float          # vehicles / minute
    fps:              float


@dataclass
class CongestionState:
    """Current live state exposed to the dashboard and sender."""
    level:            str   = "LOW"
    vehicle_count:    int   = 0
    density:          float = 0.0
    congestion_index: float = 0.0
    count_in:         int   = 0
    count_out:        int   = 0
    rate_in:          float = 0.0
    rate_out:         float = 0.0
    fps:              float = 0.0
    avg_wait_time:    float = 0.0    # seconds (estimated)
    color:            tuple = field(default_factory=lambda: config.COLOR_LOW)
    timestamp:        float = field(default_factory=time.time)


# ──────────────────────────────────────────────────────────────────────────────
# Analyzer
# ──────────────────────────────────────────────────────────────────────────────

class CongestionAnalyzer:
    """
    Stateful congestion analyzer.

    Call update() once per processed frame; query state at any time.
    """

    def __init__(
        self,
        road_capacity:      int   = ROAD_CAPACITY,
        low_max_vehicles:   int   = LOW_MAX_VEHICLES,
        med_max_vehicles:   int   = MED_MAX_VEHICLES,
        low_max_density:    float = LOW_MAX_DENSITY,
        med_max_density:    float = MED_MAX_DENSITY,
        history_len:        int   = 300,
    ):
        self._road_capacity    = road_capacity
        self._low_v            = low_max_vehicles
        self._med_v            = med_max_vehicles
        self._low_d            = low_max_density
        self._med_d            = med_max_density

        # Rolling history for smoothing
        self._count_history:   Deque[int]   = deque(maxlen=history_len)
        self._density_history: Deque[float] = deque(maxlen=history_len)
        self._snapshots:       Deque[TrafficSnapshot] = deque(maxlen=history_len)

        # Time-windowed event lists for rate calculation
        self._in_events:  List[float] = []
        self._out_events: List[float] = []
        self._window      = config.RATE_WINDOW_SECONDS

        # Running totals
        self._total_in    = 0
        self._total_out   = 0
        self._prev_count  = 0
        self._start_time  = time.time()

        # Public state
        self.state        = CongestionState()

    # ── main update method ────────────────────────────────────────────────────

    def update(
        self,
        vehicle_count: int,
        count_in:      int,
        count_out:     int,
        fps:           float,
        new_in:        int = 0,   # vehicles that newly crossed in this frame
        new_out:       int = 0,   # vehicles that newly crossed out this frame
    ) -> CongestionState:
        """
        Compute all traffic metrics and return the updated CongestionState.

        Parameters
        ----------
        vehicle_count : current visible vehicle count
        count_in      : cumulative IN crossings since start
        count_out     : cumulative OUT crossings since start
        fps           : current FPS
        new_in        : new IN events this frame (for rate tracking)
        new_out       : new OUT events this frame
        """
        now = time.time()

        # ── rate events ────────────────────────────────────────────────────
        for _ in range(new_in):
            self._in_events.append(now)
        for _ in range(new_out):
            self._out_events.append(now)
        self._prune_events(now)

        rate_in  = self._rate(self._in_events)
        rate_out = self._rate(self._out_events)

        # ── density ────────────────────────────────────────────────────────
        density = min(vehicle_count / max(self._road_capacity, 1), 1.0)
        self._count_history.append(vehicle_count)
        self._density_history.append(density)

        # ── congestion index ───────────────────────────────────────────────
        # Congestion Index = (count × estimated_wait) / max(avg_speed, 1)
        # We estimate wait time as proportional to density,
        # and average speed as inversely proportional to density.
        avg_wait_time    = density * 120.0            # 0 – 120 seconds
        avg_speed_factor = max(1.0 - density, 0.05)  # normalized 0.05 – 1.0
        congestion_index = (vehicle_count * avg_wait_time) / (avg_speed_factor * 100)

        # ── level classification ───────────────────────────────────────────
        level = self._classify(vehicle_count, density)
        color = {
            "LOW":    config.COLOR_LOW,
            "MEDIUM": config.COLOR_MEDIUM,
            "HIGH":   config.COLOR_HIGH,
        }[level]

        # ── build state ────────────────────────────────────────────────────
        self.state = CongestionState(
            level            = level,
            vehicle_count    = vehicle_count,
            density          = density,
            congestion_index = congestion_index,
            count_in         = count_in,
            count_out        = count_out,
            rate_in          = rate_in,
            rate_out         = rate_out,
            fps              = fps,
            avg_wait_time    = avg_wait_time,
            color            = color,
            timestamp        = now,
        )

        # ── snapshot history ───────────────────────────────────────────────
        self._snapshots.append(TrafficSnapshot(
            timestamp        = now,
            vehicle_count    = vehicle_count,
            density          = density,
            congestion_index = congestion_index,
            level            = level,
            count_in         = count_in,
            count_out        = count_out,
            rate_in          = rate_in,
            rate_out         = rate_out,
            fps              = fps,
        ))

        return self.state

    # ── smoothed getters ──────────────────────────────────────────────────────

    def smoothed_count(self, window: int = 10) -> float:
        """Rolling-average vehicle count over last N frames."""
        if not self._count_history:
            return 0.0
        recent = list(self._count_history)[-window:]
        return sum(recent) / len(recent)

    def smoothed_density(self, window: int = 10) -> float:
        """Rolling-average density over last N frames."""
        if not self._density_history:
            return 0.0
        recent = list(self._density_history)[-window:]
        return sum(recent) / len(recent)

    def recent_snapshots(self, n: int = 60) -> List[TrafficSnapshot]:
        return list(self._snapshots)[-n:]

    # ── private helpers ───────────────────────────────────────────────────────

    def _classify(self, count: int, density: float) -> str:
        """
        Two-factor classification: both count AND density must agree.
        Count wins if they disagree (more conservative).
        """
        # by count
        if count <= self._low_v:
            level_by_count = "LOW"
        elif count <= self._med_v:
            level_by_count = "MEDIUM"
        else:
            level_by_count = "HIGH"

        # by density
        if density <= self._low_d:
            level_by_density = "LOW"
        elif density <= self._med_d:
            level_by_density = "MEDIUM"
        else:
            level_by_density = "HIGH"

        # take the higher (worse) of the two
        order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
        if order[level_by_count] >= order[level_by_density]:
            return level_by_count
        return level_by_density

    def _rate(self, events: List[float]) -> float:
        """Events-per-minute from a time-stamped list."""
        if not events:
            return 0.0
        elapsed = max(time.time() - events[0], 1e-6)
        return len(events) / elapsed * 60.0

    def _prune_events(self, now: float):
        cutoff = now - self._window
        self._in_events  = [t for t in self._in_events  if t >= cutoff]
        self._out_events = [t for t in self._out_events if t >= cutoff]
