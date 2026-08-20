"""
yolo_detector.py
================
YOLOv8-based vehicle detection pipeline.
Handles model loading, inference, bounding-box drawing, and returns
structured detection results for the tracker and dashboard.
"""

import cv2
import numpy as np
import logging
import time
from typing import List, Dict, Optional, Tuple
from pathlib import Path

import config
from utils import centroid, put_text_shadow

logger = logging.getLogger(__name__)

# Lazy import – ultralytics is only imported when the detector is created,
# so the rest of the project still loads if ultralytics is unavailable.
try:
    from ultralytics import YOLO
    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False
    logger.warning("ultralytics not installed – YOLO detection disabled.")


# ──────────────────────────────────────────────────────────────────────────────
# Colour palette per vehicle class
# ──────────────────────────────────────────────────────────────────────────────
CLASS_COLORS: Dict[str, Tuple[int,int,int]] = {
    "car":        (0,   200, 255),   # yellow
    "motorcycle": (0,   255, 150),   # green-yellow
    "bus":        (255, 100,   0),   # blue-orange
    "truck":      (180,   0, 255),   # purple
}


class YOLODetector:
    """
    Wraps a YOLOv8 model and exposes a simple detect() method that returns
    a list of detection dicts compatible with CentroidTracker.
    """

    def __init__(
        self,
        model_path:  str   = config.MODEL_PATH,
        confidence:  float = config.YOLO_CONFIDENCE,
        iou:         float = config.YOLO_IOU,
        device:      str   = config.YOLO_DEVICE,
        img_size:    int   = config.YOLO_IMG_SIZE,
        class_ids:   Dict[int, str] = config.VEHICLE_CLASS_IDS,
    ):
        if not ULTRALYTICS_AVAILABLE:
            raise RuntimeError(
                "ultralytics package is required. "
                "Run: pip install ultralytics"
            )

        model_path = Path(model_path)

        # Auto-download yolov8n.pt if not present
        if not model_path.exists():
            logger.info("Model not found at %s – will auto-download.", model_path)
            model_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info("Loading YOLO model from %s …", model_path)
        self.model      = YOLO(str(model_path))
        self.confidence = confidence
        self.iou        = iou
        self.device     = device
        self.img_size   = img_size
        self.class_ids  = class_ids          # {coco_id: "label"}
        self._frame_num = 0

        # Warm up the model
        dummy = np.zeros((img_size, img_size, 3), dtype=np.uint8)
        self.model(dummy, verbose=False)
        logger.info("YOLO model ready (device=%s).", device)

    # ── detection ─────────────────────────────────────────────────────────────

    def detect(self, frame: np.ndarray) -> List[Dict]:
        """
        Run YOLOv8 inference on a single frame.

        Returns
        -------
        list of dicts:
            {
              'bbox':        [x1, y1, x2, y2],
              'class_id':    int,
              'class_name':  str,
              'confidence':  float,
              'centroid':    (cx, cy),
            }
        """
        self._frame_num += 1
        results = self.model(
            frame,
            imgsz     = self.img_size,
            conf      = self.confidence,
            iou       = self.iou,
            device    = self.device,
            classes   = list(self.class_ids.keys()),
            verbose   = False,
        )

        detections: List[Dict] = []
        for r in results:
            if r.boxes is None:
                continue
            boxes = r.boxes.xyxy.cpu().numpy()    # [N, 4]
            confs = r.boxes.conf.cpu().numpy()    # [N]
            clsids= r.boxes.cls.cpu().numpy()     # [N]

            for box, conf, cls_id in zip(boxes, confs, clsids):
                cls_id = int(cls_id)
                if cls_id not in self.class_ids:
                    continue
                x1, y1, x2, y2 = box.astype(int).tolist()
                cx, cy = centroid([x1, y1, x2, y2])
                detections.append({
                    "bbox":       [x1, y1, x2, y2],
                    "class_id":   cls_id,
                    "class_name": self.class_ids[cls_id],
                    "confidence": float(conf),
                    "centroid":   (cx, cy),
                })

        return detections

    # ── drawing ───────────────────────────────────────────────────────────────

    def draw_detections(
        self,
        frame:      np.ndarray,
        detections: List[Dict],
        tracks:     Optional[Dict] = None,   # id → Track
        line_y:     Optional[int]  = None,
    ) -> np.ndarray:
        """
        Draw bounding boxes, labels, confidence, tracking IDs,
        counting line and trail history on the frame (in-place).
        """
        h, w = frame.shape[:2]

        # ── counting line ──────────────────────────────────────────────────
        if line_y is not None:
            cv2.line(frame, (0, line_y), (w, line_y),
                     config.COLOR_LINE, 2, cv2.LINE_AA)
            put_text_shadow(frame, "Counting Line",
                            (10, line_y - 8), 0.45, config.COLOR_LINE)

        # ── active track trails ────────────────────────────────────────────
        if tracks:
            for track in tracks.values():
                if track.disappeared > 0 or len(track.history) < 2:
                    continue
                pts = np.array(track.history[-20:], dtype=np.int32).reshape(-1, 1, 2)
                cv2.polylines(frame, [pts], False,
                              CLASS_COLORS.get(track.class_name, (200, 200, 200)),
                              1, cv2.LINE_AA)

        # ── bounding boxes and labels ──────────────────────────────────────
        drawn_ids = set()
        if tracks:
            for track in tracks.values():
                if track.disappeared > 0:
                    continue
                self._draw_single_box(frame, track.bbox, track.class_name,
                                      track.confidence, track_id=track.id)
                drawn_ids.add(id(track))

        # draw raw detections that have no track yet
        if not tracks:
            for det in detections:
                self._draw_single_box(frame, det["bbox"],
                                      det["class_name"], det["confidence"])

        return frame

    # ── private ───────────────────────────────────────────────────────────────

    def _draw_single_box(
        self,
        frame:      np.ndarray,
        bbox:       List[int],
        class_name: str,
        confidence: float,
        track_id:   Optional[int] = None,
    ):
        x1, y1, x2, y2 = bbox
        color = CLASS_COLORS.get(class_name, config.COLOR_BOX_DEFAULT)

        # box
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2, cv2.LINE_AA)

        # corner accents for a "tech" look
        corner_len = max(8, (x2 - x1) // 6)
        for (sx, sy, dx, dy) in [
            (x1, y1,  1,  1), (x2, y1, -1,  1),
            (x1, y2,  1, -1), (x2, y2, -1, -1),
        ]:
            cv2.line(frame, (sx, sy), (sx + dx * corner_len, sy), color, 2)
            cv2.line(frame, (sx, sy), (sx, sy + dy * corner_len), color, 2)

        # label
        label = f"ID{track_id} " if track_id is not None else ""
        label += f"{class_name} {confidence:.0%}"

        (tw, th), baseline = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, 0.50, 1
        )
        lx, ly = x1, max(y1 - 4, th + 4)
        cv2.rectangle(frame, (lx, ly - th - baseline),
                      (lx + tw + 4, ly + baseline),
                      color, cv2.FILLED)
        cv2.putText(frame, label, (lx + 2, ly),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.50,
                    (0, 0, 0), 1, cv2.LINE_AA)
