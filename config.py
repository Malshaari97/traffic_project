"""
config.py
=========
Central configuration for the Real-Time Traffic Congestion Detection System.
Edit this file to adjust all project parameters without touching any other code.
"""

import os

# ──────────────────────────────────────────────
# PATHS
# ──────────────────────────────────────────────
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
VIDEO_PATH  = os.path.join(BASE_DIR, "videos", "traffic.mp4")
MODEL_PATH  = os.path.join(BASE_DIR, "models",  "yolov8n.pt")
LOG_PATH    = os.path.join(BASE_DIR, "logs",    "traffic_log.csv")
SUMO_CFG    = os.path.join(BASE_DIR, "sumo", "2026-04-21-06-15-17", "osm.sumocfg")

# ──────────────────────────────────────────────
# VIDEO SOURCE
# Modes: "file" | "webcam" | "esp32"
# ──────────────────────────────────────────────
VIDEO_SOURCE_MODE = "file"          # change to "esp32" or "webcam" as needed
WEBCAM_INDEX      = 0               # 0 = default webcam
ESP32_STREAM_URL  = "http://192.168.1.100:81/stream"  # ESP32-CAM MJPEG URL

# ──────────────────────────────────────────────
# YOLO SETTINGS
# ──────────────────────────────────────────────
YOLO_CONFIDENCE   = 0.40            # minimum confidence threshold (0-1)
YOLO_IOU          = 0.45            # IOU threshold for NMS
YOLO_DEVICE       = "cpu"           # "cpu" | "cuda" | "0" (GPU index)
YOLO_IMG_SIZE     = 640             # inference image size (pixels)

# Vehicle class IDs in COCO dataset used by YOLOv8
VEHICLE_CLASS_IDS = {
    2:  "car",
    3:  "motorcycle",
    5:  "bus",
    7:  "truck",
}

# ──────────────────────────────────────────────
# TRACKING SETTINGS
# ──────────────────────────────────────────────
MAX_DISAPPEARED   = 30              # frames before a track is dropped
MAX_DISTANCE      = 80              # max pixel distance for centroid match
TRACK_BUFFER      = 30             # ByteTrack buffer length (frames)

# ──────────────────────────────────────────────
# COUNTING LINE
# Values are fractions of frame height (0.0 – 1.0)
# The counting line is drawn horizontally at this y-fraction
# ──────────────────────────────────────────────
COUNT_LINE_Y_RATIO = 0.55           # counting line at 55% from top

# ──────────────────────────────────────────────
# CONGESTION THRESHOLDS
# ──────────────────────────────────────────────
CONGESTION_LOW_MAX    = 10          # ≤ 10 vehicles  → LOW
CONGESTION_MED_MAX    = 25          # 11-25 vehicles → MEDIUM
# anything > 25 → HIGH

DENSITY_LOW_MAX       = 0.25        # occupancy ratio 0-0.25 → LOW
DENSITY_MED_MAX       = 0.55        # 0.25-0.55       → MEDIUM

# ──────────────────────────────────────────────
# RATE CALCULATION WINDOW (seconds)
# ──────────────────────────────────────────────
RATE_WINDOW_SECONDS   = 60          # vehicles-per-minute window

# ──────────────────────────────────────────────
# FPS SETTINGS
# ──────────────────────────────────────────────
TARGET_FPS            = 25          # target frame rate cap
FRAME_SKIP            = 0           # skip N frames between detections (0 = none)

# ──────────────────────────────────────────────
# ROAD AREA (used for density calculation)
# Approximate number of vehicles that fit on the
# monitored road segment when fully packed
# ──────────────────────────────────────────────
ROAD_CAPACITY         = 50          # vehicles (tunable)

# ──────────────────────────────────────────────
# DASHBOARD SETTINGS
# ──────────────────────────────────────────────
SHOW_DASHBOARD        = True
DASHBOARD_ALPHA       = 0.65        # overlay transparency
WINDOW_NAME           = "Traffic Monitor"

# ──────────────────────────────────────────────
# ESP32 SENDER SETTINGS
# ──────────────────────────────────────────────
ESP32_RECEIVER_IP     = "192.168.1.101"   # IP of ESP32 receiver
ESP32_RECEIVER_PORT   = 80                # HTTP port on ESP32 receiver
ESP32_SEND_INTERVAL   = 5.0              # seconds between state updates
ESP32_USE_SERIAL      = False             # True = serial, False = HTTP
SERIAL_PORT           = "COM3"            # Windows COM port for serial
SERIAL_BAUD           = 115200

# ──────────────────────────────────────────────
# SUMO SETTINGS
# ──────────────────────────────────────────────
SUMO_ENABLED          = True             # True to enable SUMO integration
SUMO_BINARY           = "sumo-gui"        # "sumo" (headless) | "sumo-gui"
SUMO_PORT             = 8813              # TraCI port
SUMO_STEP_LENGTH      = 0.1              # simulation step in seconds
SUMO_SYNC_INTERVAL    = 1                # sync YOLO→SUMO every N frames
SUMO_ROUTE_ID         = "route_0"
SUMO_EDGE_ID          = "569584474#4"

# ──────────────────────────────────────────────
# LOGGING
# ──────────────────────────────────────────────
LOG_INTERVAL_SECONDS  = 10               # write to CSV every N seconds
LOG_CONSOLE           = True             # print logs to console
LOG_LEVEL             = "INFO"           # DEBUG | INFO | WARNING | ERROR

# ──────────────────────────────────────────────
# MULTITHREADING
# ──────────────────────────────────────────────
USE_THREADING         = True             # decode frames in background thread
FRAME_QUEUE_SIZE      = 4               # max frames buffered in queue

# ──────────────────────────────────────────────
# COLORS  (BGR)
# ──────────────────────────────────────────────
COLOR_LOW             = (0,   200,   0)   # green
COLOR_MEDIUM          = (0,   200, 255)   # yellow
COLOR_HIGH            = (0,     0, 255)   # red
COLOR_BOX_DEFAULT     = (255, 140,   0)   # orange bounding box
COLOR_LINE            = (255, 255,   0)   # cyan counting line
COLOR_TEXT            = (255, 255, 255)   # white
COLOR_BG_OVERLAY      = (20,   20,  20)   # dark dashboard bg
