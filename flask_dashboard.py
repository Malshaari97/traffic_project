"""
flask_dashboard.py
==================
Optional Flask-based web dashboard for the traffic monitoring system.

Provides a live browser dashboard at  http://localhost:5000
showing real-time statistics, a live annotated MJPEG stream,
and a scrolling data chart.

Can run alongside main.py (sharing the CongestionAnalyzer state)
or as a standalone viewer consuming data from the CSV log.

Usage:
    # Run alongside main.py – import and start in main.py (see below)
    python flask_dashboard.py           # standalone demo mode

Requirements:
    pip install flask

Architecture:
    flask_dashboard.py runs in its own thread (Flask dev server).
    It reads a shared AppState object that main.py updates each frame.
    The /stream endpoint serves MJPEG (annotated frames pushed via a queue).
    The /api/state endpoint returns JSON for the live stats panel.
    The /api/history endpoint returns recent snapshots for charting.
"""

import threading
import time
import io
import json
import logging
from collections import deque
from typing import Optional, Deque

import numpy as np

logger = logging.getLogger(__name__)

try:
    from flask import Flask, Response, render_template_string, jsonify
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False
    logger.warning("Flask not installed. Run: pip install flask")


# ──────────────────────────────────────────────────────────────────────────────
# Shared state object (main.py writes, Flask reads)
# ──────────────────────────────────────────────────────────────────────────────

class AppState:
    """Thread-safe container shared between the pipeline and Flask."""

    def __init__(self, history_len: int = 120):
        self._lock     = threading.Lock()
        self._frame:   Optional[bytes]  = None      # JPEG bytes
        self._state_d: dict = {}                    # latest CongestionState as dict
        self._history: Deque[dict] = deque(maxlen=history_len)

    def push_frame(self, jpeg_bytes: bytes):
        with self._lock:
            self._frame = jpeg_bytes

    def push_state(self, state):
        """Accept a CongestionState object."""
        d = {
            "level":            state.level,
            "vehicle_count":    state.vehicle_count,
            "density":          round(state.density * 100, 1),
            "congestion_index": round(state.congestion_index, 3),
            "count_in":         state.count_in,
            "count_out":        state.count_out,
            "rate_in":          round(state.rate_in, 2),
            "rate_out":         round(state.rate_out, 2),
            "fps":              round(state.fps, 1),
            "avg_wait_s":       round(state.avg_wait_time, 1),
            "timestamp":        time.strftime("%H:%M:%S",
                                              time.localtime(state.timestamp)),
        }
        with self._lock:
            self._state_d = d
            self._history.append(d)

    def get_frame(self) -> Optional[bytes]:
        with self._lock:
            return self._frame

    def get_state(self) -> dict:
        with self._lock:
            return dict(self._state_d)

    def get_history(self) -> list:
        with self._lock:
            return list(self._history)


# ──────────────────────────────────────────────────────────────────────────────
# HTML template (self-contained, no CDN required)
# ──────────────────────────────────────────────────────────────────────────────

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Traffic Monitor Dashboard</title>
<style>
  :root {
    --bg: #0d0d0d; --panel: #1a1a2e; --border: #2a2a4a;
    --low: #00c853; --med: #ffd600; --high: #f44336;
    --text: #e0e0e0; --muted: #888; --accent: #448aff;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: var(--bg); color: var(--text);
         font-family: 'Segoe UI', monospace; }
  header { background: var(--panel); border-bottom: 1px solid var(--border);
           padding: 12px 20px; display: flex; align-items: center; gap: 12px; }
  header h1 { font-size: 1.1rem; letter-spacing: 2px;
              color: var(--accent); text-transform: uppercase; }
  #uptime { margin-left: auto; color: var(--muted); font-size: .8rem; }
  .container { display: grid; grid-template-columns: 1fr 320px;
               gap: 12px; padding: 12px; height: calc(100vh - 52px); }
  /* video panel */
  .video-panel { background: #000; border: 1px solid var(--border);
                 border-radius: 6px; overflow: hidden;
                 display: flex; align-items: center; justify-content: center; }
  .video-panel img { max-width: 100%; max-height: 100%; object-fit: contain; }
  /* sidebar */
  .sidebar { display: flex; flex-direction: column; gap: 10px; overflow-y: auto; }
  .card { background: var(--panel); border: 1px solid var(--border);
          border-radius: 6px; padding: 14px; }
  .card h3 { font-size: .7rem; text-transform: uppercase; letter-spacing: 1.5px;
             color: var(--muted); margin-bottom: 10px; }
  .badge { display: inline-block; padding: 6px 18px; border-radius: 4px;
           font-size: 1.4rem; font-weight: bold; letter-spacing: 3px;
           text-shadow: 0 0 8px currentColor; }
  .LOW    { background: rgba(0,200,83,.15);  color: var(--low);  border: 1px solid var(--low); }
  .MEDIUM { background: rgba(255,214,0,.12); color: var(--med);  border: 1px solid var(--med); }
  .HIGH   { background: rgba(244,67,54,.15); color: var(--high); border: 1px solid var(--high); }
  .stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .stat { background: #111; border-radius: 4px; padding: 8px 10px; }
  .stat .lbl { font-size: .65rem; color: var(--muted); text-transform: uppercase; }
  .stat .val { font-size: 1.1rem; font-weight: bold; color: var(--text); margin-top: 2px; }
  .bar-wrap { background: #111; border-radius: 3px; height: 10px; overflow: hidden; margin-top: 6px; }
  .bar      { height: 100%; border-radius: 3px; transition: width .4s ease; }
  canvas { width: 100%; height: 80px; }
</style>
</head>
<body>
<header>
  <div style="width:10px;height:10px;border-radius:50%;background:#00c853;" id="dot"></div>
  <h1>Traffic Monitor</h1>
  <span id="uptime">connecting …</span>
</header>

<div class="container">
  <!-- Live stream -->
  <div class="video-panel">
    <img id="stream" src="/stream" alt="Live Stream">
  </div>

  <!-- Sidebar -->
  <div class="sidebar">
    <!-- Congestion badge -->
    <div class="card" style="text-align:center">
      <h3>Congestion Level</h3>
      <div class="badge LOW" id="badge">LOW</div>
    </div>

    <!-- Stats grid -->
    <div class="card">
      <h3>Live Statistics</h3>
      <div class="stat-grid">
        <div class="stat"><div class="lbl">Vehicles</div><div class="val" id="count">—</div></div>
        <div class="stat"><div class="lbl">FPS</div><div class="val" id="fps">—</div></div>
        <div class="stat"><div class="lbl">Rate IN</div><div class="val" id="rate_in">—</div></div>
        <div class="stat"><div class="lbl">Rate OUT</div><div class="val" id="rate_out">—</div></div>
        <div class="stat"><div class="lbl">Count IN</div><div class="val" id="count_in">—</div></div>
        <div class="stat"><div class="lbl">Count OUT</div><div class="val" id="count_out">—</div></div>
        <div class="stat"><div class="lbl">Est. Wait</div><div class="val" id="wait">—</div></div>
        <div class="stat"><div class="lbl">CI</div><div class="val" id="ci">—</div></div>
      </div>
    </div>

    <!-- Density bar -->
    <div class="card">
      <h3>Road Density <span id="density_pct" style="float:right;color:#fff">0%</span></h3>
      <div class="bar-wrap">
        <div class="bar" id="density_bar" style="width:0%;background:var(--low)"></div>
      </div>
    </div>

    <!-- Vehicle count chart -->
    <div class="card">
      <h3>Vehicle Count History</h3>
      <canvas id="chart"></canvas>
    </div>
  </div>
</div>

<script>
  const startTime = Date.now();
  let history = [];

  // ── uptime counter ────────────────────────────────────────────────────────
  setInterval(() => {
    const s = Math.floor((Date.now() - startTime) / 1000);
    const hh = String(Math.floor(s/3600)).padStart(2,'0');
    const mm = String(Math.floor((s%3600)/60)).padStart(2,'0');
    const ss = String(s%60).padStart(2,'0');
    document.getElementById('uptime').textContent = `UP ${hh}:${mm}:${ss}`;
  }, 1000);

  // ── poll state API ────────────────────────────────────────────────────────
  async function fetchState() {
    try {
      const r = await fetch('/api/state');
      if (!r.ok) return;
      const d = await r.json();
      document.getElementById('dot').style.background = '#00c853';

      const badge = document.getElementById('badge');
      badge.textContent = d.level;
      badge.className   = 'badge ' + d.level;

      document.getElementById('count').textContent    = d.vehicle_count;
      document.getElementById('fps').textContent      = d.fps;
      document.getElementById('rate_in').textContent  = d.rate_in + '/min';
      document.getElementById('rate_out').textContent = d.rate_out + '/min';
      document.getElementById('count_in').textContent = d.count_in;
      document.getElementById('count_out').textContent= d.count_out;
      document.getElementById('wait').textContent     = d.avg_wait_s + 's';
      document.getElementById('ci').textContent       = d.congestion_index;

      const pct = Math.min(d.density, 100);
      document.getElementById('density_pct').textContent = pct + '%';
      const bar = document.getElementById('density_bar');
      bar.style.width = pct + '%';
      bar.style.background =
        pct < 25 ? 'var(--low)' : pct < 55 ? 'var(--med)' : 'var(--high)';
    } catch(e) {
      document.getElementById('dot').style.background = '#f44336';
    }
  }

  // ── poll history API and draw chart ──────────────────────────────────────
  async function fetchHistory() {
    try {
      const r = await fetch('/api/history');
      if (!r.ok) return;
      history = await r.json();
      drawChart();
    } catch(e) {}
  }

  function drawChart() {
    const canvas = document.getElementById('chart');
    const ctx    = canvas.getContext('2d');
    canvas.width = canvas.offsetWidth;
    canvas.height= 80;
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0,0,W,H);

    if (history.length < 2) return;
    const vals = history.map(h => h.vehicle_count);
    const mn   = Math.min(...vals), mx = Math.max(...vals);
    const rng  = Math.max(mx - mn, 1);

    ctx.beginPath();
    ctx.strokeStyle = '#448aff';
    ctx.lineWidth   = 1.5;
    vals.forEach((v, i) => {
      const x = i / (vals.length - 1) * W;
      const y = H - 4 - ((v - mn) / rng * (H - 8));
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();

    // fill under line
    ctx.lineTo(W, H); ctx.lineTo(0, H); ctx.closePath();
    ctx.fillStyle = 'rgba(68,138,255,0.08)';
    ctx.fill();
  }

  // ── polling ───────────────────────────────────────────────────────────────
  setInterval(fetchState,   800);
  setInterval(fetchHistory, 2000);
  fetchState();
  fetchHistory();
</script>
</body>
</html>"""


# ──────────────────────────────────────────────────────────────────────────────
# Flask application
# ──────────────────────────────────────────────────────────────────────────────

def create_app(app_state: AppState) -> "Flask":
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.logger.setLevel(logging.WARNING)

    @app.route("/")
    def index():
        return render_template_string(HTML_TEMPLATE)

    @app.route("/stream")
    def stream():
        """MJPEG stream endpoint."""
        def generate():
            while True:
                frame_bytes = app_state.get_frame()
                if frame_bytes is None:
                    time.sleep(0.033)
                    continue
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n"
                    + frame_bytes
                    + b"\r\n"
                )
                time.sleep(0.033)   # ~30 fps cap
        return Response(generate(),
                        mimetype="multipart/x-mixed-replace; boundary=frame")

    @app.route("/api/state")
    def api_state():
        return jsonify(app_state.get_state())

    @app.route("/api/history")
    def api_history():
        return jsonify(app_state.get_history())

    return app


class FlaskDashboardServer:
    """
    Runs the Flask dashboard in a daemon thread.
    Integrates with the main pipeline via AppState.

    Usage in main.py
    ----------------
    from flask_dashboard import FlaskDashboardServer, AppState

    app_state = AppState()
    flask_srv = FlaskDashboardServer(app_state, host="0.0.0.0", port=5000)
    flask_srv.start()

    # Each frame:
    app_state.push_state(congestion_state)
    _, jpeg = cv2.imencode(".jpg", annotated_frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
    app_state.push_frame(jpeg.tobytes())
    """

    def __init__(self, app_state: AppState,
                 host: str = "0.0.0.0", port: int = 5000):
        self._app_state = app_state
        self._host      = host
        self._port      = port
        self._thread: Optional[threading.Thread] = None

        if not FLASK_AVAILABLE:
            raise RuntimeError("Flask not installed. Run: pip install flask")

        self._app = create_app(app_state)

    def start(self):
        self._thread = threading.Thread(
            target=self._app.run,
            kwargs={"host": self._host, "port": self._port,
                    "threaded": True, "use_reloader": False,
                    "debug": False},
            daemon=True,
            name="FlaskDashboard",
        )
        self._thread.start()
        logger.info("Flask dashboard running at http://%s:%d",
                    self._host, self._port)
        print(f"\n[Flask] Dashboard → http://localhost:{self._port}\n")


# ──────────────────────────────────────────────────────────────────────────────
# Standalone demo  (python flask_dashboard.py)
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import cv2
    import random

    if not FLASK_AVAILABLE:
        print("Install Flask:  pip install flask")
        exit(1)

    logging.basicConfig(level=logging.INFO)

    print("Starting Flask dashboard demo (synthetic data) …")
    print("Open http://localhost:5000 in your browser.\n")

    state_obj = AppState()
    server    = FlaskDashboardServer(state_obj, host="0.0.0.0", port=5000)
    server.start()

    # Simulate data updates
    class FakeState:
        pass

    t = 0.0
    while True:
        t += 0.1
        count = int(10 + 20 * abs(np.sin(t * 0.3)) + random.uniform(-2, 2))

        s = FakeState()
        s.level            = "LOW" if count < 10 else ("MEDIUM" if count < 25 else "HIGH")
        s.vehicle_count    = count
        s.density          = count / 50.0
        s.congestion_index = count * 0.8
        s.count_in         = int(t * 2)
        s.count_out        = int(t * 1.5)
        s.rate_in          = 12.0 + random.uniform(-2, 2)
        s.rate_out         = 9.0  + random.uniform(-1, 1)
        s.fps              = 25.0 + random.uniform(-1, 1)
        s.avg_wait_time    = s.density * 120
        s.timestamp        = time.time()

        state_obj.push_state(s)

        # synthetic frame
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        color = (0,200,0) if s.level == "LOW" else ((0,200,255) if s.level == "MEDIUM" else (0,0,255))
        cv2.putText(frame, f"DEMO – {s.level}", (120, 220),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.5, color, 3)
        cv2.putText(frame, f"Vehicles: {count}", (200, 280),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255,255,255), 2)
        _, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        state_obj.push_frame(jpeg.tobytes())

        time.sleep(0.1)
