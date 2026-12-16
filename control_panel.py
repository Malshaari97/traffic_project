"""Local, single-run operator console. No external map or cloud service."""
import math
import secrets
import threading
import time
import webbrowser
from collections import Counter
from pathlib import Path

import cv2
from flask import Flask, Response, abort, jsonify, render_template, request, send_file

import config
from congestion import CongestionAnalyzer
from insights import forecast, roads
from reports import export

VIDEOS = Path(config.BASE_DIR) / "videos"


def videos():
    return sorted(p.name for p in VIDEOS.iterdir() if p.is_file()
                  and p.suffix.lower() in {".mp4", ".avi", ".mov", ".mkv"}
                  and p.resolve().parent == VIDEOS.resolve())


class Panel:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.reset("Preview", "Synthetic demo")
        analyzer = CongestionAnalyzer()
        for i in range(120):
            n = round(16+7*math.sin(i/8)+4*math.sin(i/3)+5*math.cos(i/16))
            self.record(i, analyzer.update(max(0, n), i//2, i//3, 25), {})
        self.volumes = {e["id"]: (j*13 % 7)+1 for j,e in enumerate(roads()) if j%5 == 0}
        self.volumes[config.SUMO_EDGE_ID] = 3

    def reset(self, status, source):
        self.status, self.source = status, source
        self.rows, self.volumes, self.frame = [], {}, None
        self.error = ""
        self.start_time = self.last_frame = None
        self.prediction = None
        self.tracker = "Sample data"
        self.sumo = False

    def record(self, sec, state, sim):
        row = dict(sec=sec, count=state.vehicle_count, level=state.level,
                   incoming=state.count_in, outgoing=state.count_out, fps=round(state.fps, 1),
                   density=round(state.density*100, 1), speed=sim.get("edge_speed_mps"),
                   wait=sim.get("edge_wait_s"))
        if self.rows and self.rows[-1]["sec"] == sec:
            self.rows[-1] = row
            row["prediction"] = self.prediction and self.prediction["count"]
        else:
            self.rows.append(row)
            self.prediction = forecast(self.rows)
            row["prediction"] = self.prediction and self.prediction["count"]

    def publish(self, state, simulation, frame, media_time=None):
        now = time.monotonic()
        if self.start_time is None:
            self.start_time = now
        sec = int(media_time if media_time is not None else now-self.start_time)
        if self.last_frame is None or now-self.last_frame >= .09:
            self.last_frame = now
            h, w = frame.shape[:2]
            if w > 960:
                frame = cv2.resize(frame, (960, round(h*960/w)))
            self.frame = cv2.imencode(".jpg", frame)[1].tobytes()
        with self.lock:
            self.status = "Running"
            self.sumo = bool(simulation.get("connected"))
            if self.sumo and (not self.rows or sec != self.rows[-1]["sec"]):
                from sumo_controller import traci
                self.volumes = dict(Counter(traci.vehicle.getRoadID(v)
                                            for v in simulation["vehicle_ids"]))
            if not self.sumo:
                self.volumes = {}
            self.record(sec, state, simulation)

    def waiting(self):
        self.status = "Waiting for camera"
        self.sumo = False
        self.volumes = {}
        self.frame = None

    def start(self, data):
        source = data.get("source")
        tracker = data.get("tracker")
        if source not in ("file", "webcam", "esp32") or tracker not in ("bytetrack", "centroid"):
            abort(400)
        argv = ["--source", source, "--tracker", tracker, "--headless"]
        if source == "file":
            if data.get("video") not in videos():
                abort(400, "Choose a video in the videos folder.")
            argv += ["--video", str(VIDEOS/data["video"])]
        if not data.get("sumo"):
            argv.append("--no-sumo")
        if not data.get("sender"):
            argv.append("--no-esp32")
        with self.lock:
            if self.thread and self.thread.is_alive():
                abort(409)
            self.reset("Loading", data["video"] if source == "file" else source)
            self.tracker = tracker
            self.cancel.clear()
            self.thread = threading.Thread(target=self.run, args=(argv,), daemon=True)
            self.thread.start()

    def run(self, argv):
        monitor = None
        try:
            from main import TrafficMonitor, parse_args
            monitor = TrafficMonitor(parse_args(argv), self)
            if not self.cancel.is_set():
                monitor.start()
            self.status = "Stopped" if self.cancel.is_set() else "Complete"
        except Exception as exc:
            self.error = str(exc)
            self.status = "Failed"
        finally:
            if monitor:
                monitor.stop()


def create_app(panel):
    app = Flask(__name__)
    token = secrets.token_urlsafe()

    @app.before_request
    def local_only():
        if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
            abort(403)
        if request.method == "POST" and request.headers.get("X-Panel") != token:
            abort(403)

    @app.get("/")
    def home():
        return render_template("panel.html", token=token, edge=config.SUMO_EDGE_ID)

    @app.get("/api/network")
    def network():
        import gzip
        import xml.etree.ElementTree as ET
        with gzip.open(Path(config.SUMO_CFG).with_name("osm.poly.xml.gz")) as f:
            shapes = ET.parse(f).findall("poly")
        buildings = [[[round(float(p[0])), round(1318-float(p[1]))]
                      for p in (point.split(",") for point in shape.get("shape").split())]
                     for shape in shapes if shape.get("type", "").startswith("building")]
        return jsonify(edges=roads(), buildings=buildings)

    @app.get("/api/videos")
    def choices():
        return jsonify(videos())

    @app.get("/api/state")
    def snapshot():
        with panel.lock:
            busy = bool(panel.thread and panel.thread.is_alive())
            return jsonify(status="Stopping" if busy and panel.cancel.is_set() else panel.status,
                           busy=busy, source=panel.source, tracker=panel.tracker,
                           error=panel.error, rows=panel.rows[-120:], frame=bool(panel.frame),
                           sumo=panel.sumo, volumes=panel.volumes, prediction=panel.prediction)

    @app.get("/frame")
    def frame():
        return Response(panel.frame or b"", mimetype="image/jpeg",
                        headers={"Cache-Control": "no-store"})

    @app.post("/start")
    def start():
        panel.start(request.get_json())
        return "", 204

    @app.post("/stop")
    def stop():
        panel.cancel.set()
        return "", 204

    @app.get("/report/<kind>")
    def report(kind):
        if kind not in ("xlsx", "pdf"):
            abort(404)
        with panel.lock:
            if not panel.rows:
                abort(409)
            rows, source, tracker = panel.rows.copy(), panel.source, panel.tracker
        return send_file(export(kind, rows, source, tracker), as_attachment=True,
                         download_name=f"tripoli-{int(time.time())}.{kind}", max_age=0)
    return app


def launch():
    from werkzeug.serving import make_server
    panel = Panel()
    server = make_server("127.0.0.1", 0, create_app(panel), threaded=True)
    url = f"http://127.0.0.1:{server.server_port}"
    print("Traffic control panel", url, flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        panel.cancel.set()
        if panel.thread:
            panel.thread.join(10)
        server.server_close()


if __name__ == "__main__":
    launch()
