"""
tracker.py
==========
Lightweight centroid-based multi-object tracker with direction detection.
Does NOT require DeepSORT or external trackers – works out-of-the-box.
Provides the same interface expected by yolo_detector.py and main.py.
"""

import numpy as np
from collections import OrderedDict
from typing import Dict, List, Tuple, Optional
import logging

from utils import centroid, crossed_line

logger = logging.getLogger(__name__)


class Track:
    """Represents a single tracked object."""

    def __init__(self, track_id: int, bbox, class_name: str, confidence: float):
        self.id            = track_id
        self.bbox          = bbox                   # [x1, y1, x2, y2]
        self.class_name    = class_name
        self.confidence    = confidence
        self.cx, self.cy   = centroid(bbox)
        self.prev_cx       = self.cx
        self.prev_cy       = self.cy
        self.disappeared   = 0                      # consecutive frames missed
        self.history: List[Tuple[int,int]] = [(self.cx, self.cy)]
        self.counted_in    = False
        self.counted_out   = False

    def update(self, bbox, class_name: str, confidence: float):
        self.prev_cx, self.prev_cy = self.cx, self.cy
        self.bbox       = bbox
        self.cx, self.cy = centroid(bbox)
        self.class_name = class_name
        self.confidence = confidence
        self.disappeared = 0
        self.history.append((self.cx, self.cy))
        if len(self.history) > 50:
            self.history.pop(0)

    @property
    def speed_direction(self) -> str:
        dy = self.cy - self.prev_cy
        dx = self.cx - self.prev_cx
        if abs(dy) > abs(dx):
            return "down" if dy > 0 else "up"
        return "right" if dx > 0 else "left"


class CentroidTracker:
    """
    Greedy centroid tracker:
    – matches detections to existing tracks by Euclidean distance
    – marks tracks as disappeared when not matched
    – removes tracks after max_disappeared frames
    """

    def __init__(self, max_disappeared: int = 30, max_distance: int = 80):
        self.max_disappeared = max_disappeared
        self.max_distance    = max_distance
        self._tracks: Dict[int, Track] = OrderedDict()
        self._next_id        = 0

    # ── main API ──────────────────────────────────────────────────────────────

    def update(self, detections: List[dict]) -> Dict[int, Track]:
        """
        Parameters
        ----------
        detections : list of dicts with keys:
                     'bbox'       : [x1, y1, x2, y2]
                     'class_name' : str
                     'confidence' : float

        Returns
        -------
        dict mapping track_id → Track (only active tracks)
        """
        # ── Case: no detections – age all tracks ──────────────────────────
        if not detections:
            for tid in list(self._tracks):
                self._tracks[tid].disappeared += 1
                if self._tracks[tid].disappeared > self.max_disappeared:
                    del self._tracks[tid]
            return self._tracks

        # ── Case: no existing tracks – register all ───────────────────────
        if not self._tracks:
            for det in detections:
                self._register(det)
            return self._tracks

        # ── Hungarian-lite matching by centroid distance ───────────────────
        track_ids  = list(self._tracks.keys())
        track_ctrs = np.array([(t.cx, t.cy) for t in self._tracks.values()],
                              dtype=np.float32)
        det_ctrs   = np.array([centroid(d["bbox"]) for d in detections],
                              dtype=np.float32)

        # distance matrix  [n_tracks × n_detections]
        D = np.linalg.norm(track_ctrs[:, None, :] - det_ctrs[None, :, :], axis=2)

        # greedy row-sort matching
        matched_tracks = set()
        matched_dets   = set()

        rows = D.min(axis=1).argsort()
        cols = D.argmin(axis=1)

        for row in rows:
            col = cols[row]
            if row in matched_tracks or col in matched_dets:
                continue
            if D[row, col] > self.max_distance:
                continue
            tid = track_ids[row]
            self._tracks[tid].update(
                detections[col]["bbox"],
                detections[col]["class_name"],
                detections[col]["confidence"],
            )
            matched_tracks.add(row)
            matched_dets.add(col)

        # un-matched tracks → increment disappeared
        for row, tid in enumerate(track_ids):
            if row not in matched_tracks:
                self._tracks[tid].disappeared += 1
                if self._tracks[tid].disappeared > self.max_disappeared:
                    del self._tracks[tid]

        # un-matched detections → new tracks
        for col, det in enumerate(detections):
            if col not in matched_dets:
                self._register(det)

        return self._tracks

    def get_active_tracks(self) -> List[Track]:
        """Return all tracks that have not disappeared."""
        return [t for t in self._tracks.values() if t.disappeared == 0]

    def track_count(self) -> int:
        return len(self._tracks)

    # ── private ───────────────────────────────────────────────────────────────

    def _register(self, det: dict):
        track = Track(self._next_id, det["bbox"], det["class_name"], det["confidence"])
        self._tracks[self._next_id] = track
        self._next_id += 1


# ──────────────────────────────────────────────────────────────────────────────
# Line-crossing counter (decorates tracker with IN/OUT logic)
# ──────────────────────────────────────────────────────────────────────────────

class LineCrossingCounter:
    """
    Wraps a CentroidTracker and counts vehicles that cross
    a horizontal line in either direction.
    """

    def __init__(self, tracker: CentroidTracker, line_y: int):
        self.tracker  = tracker
        self.line_y   = line_y
        self.count_in = 0
        self.count_out = 0

    def update(self, detections: List[dict]) -> Dict[int, Track]:
        tracks = self.tracker.update(detections)
        for track in tracks.values():
            if track.disappeared > 0:
                continue
            direction = crossed_line(track.prev_cy, track.cy, self.line_y)
            if direction == "in" and not track.counted_in:
                self.count_in += 1
                track.counted_in = True
                logger.debug("Vehicle %d crossed IN (total_in=%d)", track.id, self.count_in)
            elif direction == "out" and not track.counted_out:
                self.count_out += 1
                track.counted_out = True
                logger.debug("Vehicle %d crossed OUT (total_out=%d)", track.id, self.count_out)
        return tracks

    def get_active_tracks(self) -> List[Track]:
        return self.tracker.get_active_tracks()

    def track_count(self) -> int:
        return self.tracker.track_count()
