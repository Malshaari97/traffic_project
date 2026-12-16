"""Adapt Ultralytics ByteTrack IDs to the existing line counter."""
from types import SimpleNamespace

import numpy as np

import config
from tracker import CentroidTracker, Track


class ByteTracker(CentroidTracker):
    def __init__(self, confidence):
        from ultralytics.trackers.byte_tracker import BYTETracker
        super().__init__(config.TRACK_BUFFER)
        self.engine = BYTETracker(SimpleNamespace(
            track_high_thresh=confidence, track_low_thresh=min(.1, confidence / 2),
            new_track_thresh=confidence, track_buffer=config.TRACK_BUFFER,
            match_thresh=.8, fuse_score=True))
        self.low = self.engine.args.track_low_thresh

    def update(self, detections):
        from ultralytics.engine.results import Boxes
        data = np.asarray([[*d["bbox"], d["confidence"], d["class_id"]]
                           for d in detections], dtype=np.float32).reshape(-1, 6)
        for track in self._tracks.values():
            track.disappeared += 1
        # ByteTrack uses pixel coordinates only. The shape is for normalized boxes.
        for result in self.engine.update(Boxes(data, (1, 1))):
            key = int(result[4])
            values = (result[:4].astype(int).tolist(),
                      config.VEHICLE_CLASS_IDS[int(result[6])], float(result[5]))
            if key in self._tracks:
                self._tracks[key].update(*values)
            else:
                self._tracks[key] = Track(key, *values)
        for key in list(self._tracks):
            if self._tracks[key].disappeared > self.max_disappeared:
                del self._tracks[key]
        return self._tracks
