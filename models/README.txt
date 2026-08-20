YOLOv8 model weights go here.

Default model: yolov8n.pt  (nano – fastest, lowest accuracy)

The model is downloaded automatically on first run if not present.
To pre-download, run:
    python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"

Available model sizes (trade off speed vs accuracy):
  yolov8n.pt   – nano   (~3 MB,  fastest)
  yolov8s.pt   – small  (~11 MB)
  yolov8m.pt   – medium (~25 MB)
  yolov8l.pt   – large  (~43 MB)
  yolov8x.pt   – extra  (~68 MB, most accurate)

Change MODEL_PATH in config.py to switch models.
Download from: https://github.com/ultralytics/assets/releases
