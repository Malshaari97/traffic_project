# Real-Time Traffic Congestion Detection · Edition 2

[Original edition](https://github.com/Malshaari97/traffic_project/tree/main) · [Compare changes](https://github.com/Malshaari97/traffic_project/compare/main...edition-2)

Edition 2 keeps camera estimates separate from simulated road measurements.
The monitor batches crossings between sync frames and submits the final partial batch on normal shutdown.
Both injected routes follow connected roads in the supplied map.

## Open the new control panel

Extract this edition into a separate folder. On Windows run `setup_windows.bat` once, including when upgrading from the first Edition 2 build. Then double-click `launcher.bat`. With an activated Python environment you can use `python control_panel.py`.

1. The browser opens a local synthetic preview. The example numbers demonstrate the controls and are excluded from new sessions.
2. Place a clip in `videos/` (MP4, AVI, MOV or MKV). Choose **Start session**, then a video, webcam or ESP32-CAM. Configure device addresses in `config.py`. ByteTrack is the default. Centroid remains available for comparison.
3. Optionally enable SUMO and ESP32 transmission. The panel runs SUMO headlessly on a temporary copy. Click a road or select its ID to inspect its length and simulated count. Drag to pan and use the zoom buttons. The offline map covers the bundled Tripoli network only. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
4. Use **Stop session** before closing the panel. Video files finish automatically. Download **PDF** for a summary or **Excel** for the summary, chart and per-second samples. Export before starting another run. Closing the tab alone leaves the local server running. Use Ctrl+C in its terminal to exit.

The map shows simulated traffic including background vehicles. The chart counts camera tracks. The forecast fits a ridge regression to six consecutive counts to predict 15 seconds ahead after about 40 seconds of uninterrupted data. A gap over three seconds restarts learning. Video time uses frame number and nominal FPS. Live inputs use elapsed time. Forecasts are experimental and have not been validated on real traffic.

## Command line

After installing the dependencies below, run these commands from a separate checkout of the edition-2 branch.

```batch
python -m unittest -v test_edition2 test_panel
python main.py --source file --video videos/traffic.mp4 --no-esp32
python compare_runs.py logs/traffic_v2.csv
```

The tests need no camera or video. The simulation test runs on a temporary copy of the map and skips if SUMO or TraCI is unavailable.
Supply your own traffic video for the monitor. Press Q to stop. Add `--no-sumo` for camera-only analysis.

To compare the same clip across editions, pass both CSV paths to `python compare_runs.py`.
The report splits sessions when elapsed time or a cumulative count decreases.
Use separate files for short runs where a reset might be invisible.
Peak and HIGH share refer to logged samples. Averages give equal weight to each available sample.
A dash means no measurement. Camera occupancy and estimated wait remain heuristics.
SUMO readings describe simulated vehicles, including background trips. They do not establish real-world accuracy.

### Using YOLOv8 · SUMO TraCI · ESP32-CAM

A traffic monitoring project that detects vehicles in real time, estimates congestion, synchronises with a SUMO simulation, and sends alerts to a physical ESP32 device.

---

## Table of Contents
1. [System Overview](#1-system-overview)
2. [Project Structure](#2-project-structure)
3. [Python Environment Setup](#3-python-environment-setup)
4. [SUMO Installation](#4-sumo-installation)
5. [ESP32 Hardware Setup](#5-esp32-hardware-setup)
6. [Running the Project](#6-running-the-project)
7. [Running YOLO Only](#7-running-yolo-detection-only)
8. [Running SUMO Only](#8-running-sumo-only)
9. [Running Integrated Mode](#9-running-full-integrated-mode)
10. [Configuration Reference](#10-configuration-reference)
11. [Dashboard Controls](#11-dashboard-controls)
12. [Data Logging](#12-data-logging)
13. [Common Errors and Fixes](#13-common-errors-and-fixes)
14. [Architecture Diagram](#14-architecture-diagram)

---

## 1. System Overview

```
┌──────────────┐    MJPEG     ┌────────────────┐
│  ESP32-CAM   │─────────────▶│                │
│  (streamer)  │              │   main.py      │
└──────────────┘              │                │
                              │  YOLOv8        │──▶ Dashboard (OpenCV)
┌──────────────┐              │  Detector      │──▶ CSV Log
│  Video File  │─────────────▶│                │
│  /  Webcam   │              │  Tracker       │
└──────────────┘              │  Congestion    │
                              │  Analyzer      │
                              └───────┬────────┘
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                  ▼
             ┌──────────┐    ┌──────────────┐   ┌───────────────┐
             │  SUMO    │    │ ESP32 Sender │   │  CSV Logger   │
             │  TraCI   │    │ (HTTP/Serial)│   │  traffic_v2  │
             └──────────┘    └──────┬───────┘   └───────────────┘
                                    │
                             ┌──────▼──────┐
                             │ ESP32 DevKit│
                             │ LED: G/Y/R  │
                             └─────────────┘
```

**Congestion levels:**

| Level  | Vehicles | Density | LED   |
|--------|----------|---------|-------|
| LOW    | ≤ 10     | ≤ 25%   | Green |
| MEDIUM | 11–25    | 26–55%  | Yellow|
| HIGH   | > 25     | > 55%   | Red   |

---

## 2. Project Structure

```
traffic_project/
├── main.py              ← Application entry point
├── config.py            ← All settings (edit this first)
├── yolo_detector.py     ← YOLOv8 inference & drawing
├── control_panel.py     ← Local web launcher and session manager
├── insights.py          ← Road network and forecast
├── reports.py           ← PDF and Excel downloads
├── byte_tracker.py      ← ByteTrack adapter
├── tracker.py           ← Centroid tracker + line crossing
├── congestion.py        ← Density, index, level classification
├── dashboard.py         ← OpenCV HUD overlay
├── logger.py            ← CSV + console logging
├── esp32_sender.py      ← HTTP / serial sender to ESP32
├── sumo_controller.py   ← SUMO TraCI integration
├── utils.py             ← Frame source, FPS, geometry helpers
├── requirements.txt
├── README.md
│
├── videos/
│   └── traffic.mp4      ← Place your test video here
│
├── logs/
│   └── traffic_v2.csv  ← Auto-generated
│
├── models/
│   └── yolov8n.pt       ← Auto-downloaded on first run
│
├── sumo/2026-04-21-06-15-17/
│   ├── osm.sumocfg
│   ├── osm.net.xml.gz
│   ├── osm.passenger.trips.xml
│   └── osm.view.xml
│
├── esp32_cam/
│   └── esp32_cam_stream.ino   ← Arduino: ESP32-CAM streamer
│
└── esp32_receiver/
    └── esp32_receiver.ino     ← Arduino: ESP32 LED receiver
```

---

## 3. Python Environment Setup

### Prerequisites
- Windows 10/11 (64-bit)
- Python 3.11 or 3.12
- Git (optional)

### Step 1 – Create a virtual environment

```batch
cd C:\Users\YourName\traffic_project
python -m venv venv
venv\Scripts\activate
```

### Step 2 – Install dependencies

```batch
pip install --upgrade pip
pip install -r requirements.txt
```

### Step 3 – (Optional) GPU support

If you have an NVIDIA GPU:

```batch
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
```

Then in `config.py` set:
```python
YOLO_DEVICE = "cuda"   # or "0"
```

### Step 4 – Download YOLO model

The model downloads automatically on first run. To pre-download:

```python
from ultralytics import YOLO
YOLO("yolov8n.pt")   # downloads to models/ automatically
```

Or manually place `yolov8n.pt` in the `models/` folder.
Download from: https://github.com/ultralytics/assets/releases

---

## 4. SUMO Installation

SUMO is only needed if `SUMO_ENABLED = True` in `config.py`.

### Windows Install

1. Download SUMO from: https://sumo.dlr.de/docs/Downloads.php
2. Run the installer (e.g., `sumo-win64-1.19.0.msi`)
3. Set environment variables (installer may do this automatically):

```batch
setx SUMO_HOME "C:\Program Files (x86)\Eclipse\Sumo"
setx PYTHONPATH "%SUMO_HOME%\tools"
```

4. Verify installation:

```batch
sumo --version
python -c "import traci; print('TraCI OK')"
```

### Using a Real Road Network

To import from OpenStreetMap:

```batch
cd sumo
netconvert --osm-files your_city.osm --output-file osm.net.xml ^
  --geometry.remove --roundabouts.guess --ramps.guess ^
  --junctions.join --tls.guess-signals --tls.discard-simple
```

Then run:
```batch
python -m sumolib.tools.randomTrips -n osm.net.xml -r routes.rou.xml ^
  -e 3600 --period 2
```

---

## 5. ESP32 Hardware Setup

### ESP32-CAM (Streamer)

**Hardware required:**
- AI Thinker ESP32-CAM module
- FTDI USB-to-UART adapter (for programming)
- 3.3V/5V power supply

**Arduino IDE Setup:**
1. Install Arduino IDE 2.x from https://arduino.cc
2. File → Preferences → Additional boards URL:
   ```
   https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
   ```
3. Tools → Board Manager → search "esp32" → install by Espressif
4. Tools → Board → "AI Thinker ESP32-CAM"
5. Edit `esp32_cam/esp32_cam_stream.ino`:
   ```cpp
   #define WIFI_SSID  "YourNetwork"
   #define WIFI_PASS  "YourPassword"
   ```
6. Connect IO0 to GND before uploading (programming mode)
7. Upload, then disconnect IO0 from GND, reset

**Read stream URL from Serial Monitor (115200 baud):**
```
STREAM URL → http://192.168.1.100:81/stream
```

**Update config.py:**
```python
VIDEO_SOURCE_MODE = "esp32"
ESP32_STREAM_URL  = "http://192.168.1.100:81/stream"
```

---

### ESP32 Receiver (LED Controller)

**Hardware required:**
- ESP32 DevKit V1
- 3× LEDs (green, yellow, red)
- 3× 220Ω resistors
- (Optional) Piezo buzzer

**Wiring:**
```
ESP32 GPIO 25 → 220Ω → GREEN  LED → GND
ESP32 GPIO 26 → 220Ω → YELLOW LED → GND
ESP32 GPIO 27 → 220Ω → RED    LED → GND
ESP32 GPIO 32 → Buzzer (+) → GND  (optional)
ESP32 3.3V / GND → power rails
```

**Install ArduinoJson library:**
- Arduino IDE → Library Manager → search "ArduinoJson" → install by Benoit Blanchon

**Upload `esp32_receiver/esp32_receiver.ino`:**
1. Set SSID/password in the sketch
2. Select board: "ESP32 Dev Module"
3. Upload
4. Open Serial Monitor (115200) → note the IP

**Update config.py:**
```python
ESP32_RECEIVER_IP   = "192.168.1.101"   # IP shown in Serial Monitor
ESP32_RECEIVER_PORT = 80
```

---

## 6. Running the Project

### 🖥️ Running via Graphical User Interface (Recommended)

The browser panel includes source selection, tracker selection, optional SUMO and ESP32 output, tracked video, forecasts and reports. For the legacy Tk desktop controls, run `python gui_launcher.py --desktop`.

Double-click `launcher.bat` or run:
```batch
python gui_launcher.py
```

### Minimum requirements (no SUMO, no ESP32) manually

```batch
cd traffic_project
venv\Scripts\activate
python main.py --no-sumo --no-esp32
```

### With video file

```batch
python main.py --source file --video videos/traffic.mp4 --no-sumo --no-esp32
```

### With webcam

```batch
python main.py --source webcam --no-sumo --no-esp32
```

### With ESP32-CAM stream

```batch
python main.py --source esp32 --no-sumo --no-esp32
```

### All systems enabled

```batch
python main.py --source esp32
```

### GPU inference

```batch
python main.py --device cuda --no-sumo --no-esp32
```

### Command-line help

```batch
python main.py --help
```

---

## 7. Running YOLO Detection Only

To run purely for detection testing without SUMO or ESP32:

```batch
python main.py --no-sumo --no-esp32 --source file
```

To adjust confidence:
```batch
python main.py --no-sumo --no-esp32 --conf 0.35
```

To save output frames (press `S` in the window).

---

## 8. Running SUMO Only

**Test SUMO is installed:**
```batch
sumo-gui -c sumo/2026-04-21-06-15-17/osm.sumocfg
```

**Run SUMO headless with TraCI:**
```batch
sumo -c sumo/2026-04-21-06-15-17/osm.sumocfg --remote-port 8813
```

**In a second terminal – TraCI test:**
```python
import traci
traci.init(8813)
traci.simulationStep()
print(traci.vehicle.getIDList())
traci.close()
```

---

## 9. Running Full Integrated Mode

1. Ensure SUMO is installed and `SUMO_HOME` is set
2. Set `SUMO_ENABLED = True` in `config.py`
3. Configure ESP32 IPs in `config.py`
4. Run:

```batch
python main.py --source file --log-level INFO
```

Python will automatically:
- Launch SUMO-GUI
- Connect via TraCI
- Sync vehicle counts every 30 frames
- Adapt traffic light timings based on congestion
- Send levels to ESP32 every 5 seconds
- Log to CSV every 10 seconds

---

## 10. Configuration Reference

All settings are in `config.py`. Key parameters:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `VIDEO_SOURCE_MODE` | `"file"` | `"file"` / `"webcam"` / `"esp32"` |
| `YOLO_CONFIDENCE` | `0.40` | Detection threshold |
| `YOLO_DEVICE` | `"cpu"` | `"cpu"` or `"cuda"` |
| `CONGESTION_LOW_MAX` | `10` | Max vehicles for LOW |
| `CONGESTION_MED_MAX` | `25` | Max vehicles for MEDIUM |
| `COUNT_LINE_Y_RATIO` | `0.55` | Counting line height (0-1) |
| `SUMO_ENABLED` | `False` | Enable SUMO integration |
| `ESP32_SEND_INTERVAL` | `5.0` | Seconds between ESP32 updates |
| `LOG_INTERVAL_SECONDS` | `10` | CSV write interval |
| `FRAME_SKIP` | `0` | Skip N frames between detections |
| `USE_THREADING` | `True` | Background frame reader |

---

## 11. Dashboard Controls

| Key | Action |
|-----|--------|
| `Q` or `Esc` | Quit |
| `S` | Save screenshot as `snapshot_<timestamp>.jpg` |

**Dashboard elements:**
- **FPS** – real-time frame rate
- **Vehicles** – current visible count
- **Counted IN/OUT** – cumulative crossing counts
- **Rate IN/OUT** – vehicles per minute (60-second window)
- **Density bar** – road occupancy percentage
- **Congestion badge** – LOW / MEDIUM / HIGH
- **Sparkline** – vehicle count history (top-right)
- **SUMO dot** – green = connected, grey = disconnected
- **ESP32 dot** – green = last send OK within 10s

---

## 12. Data Logging

CSV file: `logs/traffic_v2.csv`

| Column | Description |
|--------|-------------|
| `timestamp` | Date/time |
| `elapsed_s` | Seconds since start |
| `vehicle_count` | Current count |
| `density_pct` | Road occupancy % |
| `congestion_index` | Computed index |
| `level` | LOW / MEDIUM / HIGH |
| `count_in` | Cumulative IN crossings |
| `count_out` | Cumulative OUT crossings |
| `rate_in_per_min` | IN rate (veh/min) |
| `rate_out_per_min` | OUT rate (veh/min) |
| `fps` | Frame rate |
| `avg_wait_s` | Camera estimate in seconds |
| `sumo_edge_count` | Vehicles on the configured road segment |
| `sumo_edge_veh_km` | Segment count divided by segment length in km |
| `sumo_edge_speed_mps` | Mean simulated speed on the segment in m/s |
| `sumo_edge_wait_s` | Mean current waiting time of vehicles on the segment in seconds |

Unavailable simulation fields are blank. Empty segments have zero density and blank speed and wait.

Application log: `logs/app.log`

---

## 13. Common Errors and Fixes

### ❌ `No module named 'ultralytics'`
```batch
pip install ultralytics
```

### ❌ `Cannot open source: videos/traffic.mp4`
Place a video file at `videos/traffic.mp4`, or run:
```batch
python main.py --source webcam
```

### ❌ `Model not found` / YOLO download fails
Manually download from:
https://github.com/ultralytics/assets/releases/latest
Place `yolov8n.pt` in the `models/` folder.

### ❌ `Frame read failed – reconnecting`
For ESP32-CAM:
- Ensure both devices are on the same Wi-Fi network
- Check the URL in `config.py` matches Serial Monitor output
- Try opening the URL in a browser first

### ❌ `traci not found`
- Ensure SUMO is installed
- Set `PYTHONPATH`:
  ```batch
  setx PYTHONPATH "C:\Program Files (x86)\Eclipse\Sumo\tools"
  ```
- Restart your terminal / VS Code

### ❌ `SUMO config not found`
- Ensure `SUMO_CFG` in `config.py` points to `sumo/2026-04-21-06-15-17/osm.sumocfg`
- Run from the `traffic_project/` root directory

### ❌ ESP32 not receiving
- Check receiver IP and port in `config.py`
- Try manually: `curl -X POST http://<ip>/congestion -d '{"level":"HIGH"}'`
- Ensure both PC and ESP32 are on the same subnet

### ❌ CUDA out of memory
```python
YOLO_DEVICE  = "cpu"
YOLO_IMG_SIZE = 416    # reduce from 640
```

### ❌ Low FPS
```python
FRAME_SKIP   = 2       # detect every 3rd frame
YOLO_IMG_SIZE = 416
```

### ❌ Too many false detections
```python
YOLO_CONFIDENCE = 0.55   # raise threshold
```

---

## 14. Architecture Diagram

```
main.py
  │
  ├── FrameSource (utils.py)
  │     └── Background thread reads frames from file/webcam/ESP32-CAM
  │
  ├── YOLODetector (yolo_detector.py)
  │     └── Runs YOLOv8n inference → list of {bbox, class, confidence}
  │
  ├── LineCrossingCounter (tracker.py)
  │     ├── ByteTracker or CentroidTracker → matches detections to Track objects
  │     └── Detects crossing of horizontal counting line → IN/OUT counts
  │
  ├── CongestionAnalyzer (congestion.py)
  │     ├── density  = count / road_capacity
  │     ├── congestion_index = (count × wait_time) / speed_factor
  │     └── level = classify(count, density)
  │
  ├── Dashboard (dashboard.py)
  │     └── Semi-transparent OpenCV HUD overlay on frame
  │
  ├── TrafficLogger (logger.py)
  │     ├── Background thread writes CSV rows every N seconds
  │     └── Python logging to console + app.log
  │
  ├── SUMOController (sumo_controller.py)
  │     ├── Launches SUMO process
  │     ├── Connects via TraCI
  │     ├── sync(count) → injects/removes vehicles
  │     └── Adapts traffic light timing to congestion level
  │
  └── ESP32Sender (esp32_sender.py)
        ├── Background thread sends level every N seconds
        └── HTTP POST or Serial write to ESP32 receiver
```

---

## License

MIT License – free to use, modify, and distribute.

## Credits

- [Ultralytics YOLOv8](https://github.com/ultralytics/ultralytics)
- [SUMO Traffic Simulator](https://sumo.dlr.de)
- [OpenCV](https://opencv.org)
- [Espressif ESP32 Arduino Core](https://github.com/espressif/arduino-esp32)
