"""
sumo_controller.py
==================
Full SUMO / TraCI integration for the traffic monitoring system.

Responsibilities:
  - Launch SUMO (or connect to a running instance)
  - Step the simulation each frame
  - Inject vehicles to match YOLO-detected counts
  - Read live speed/density data from SUMO
  - Gracefully handle SUMO not being installed

Set SUMO_ENABLED = True in config.py to activate.
"""

import os
import sys
import time
import subprocess
import logging
import threading
from typing import Optional, List, Dict

import config

logger = logging.getLogger(__name__)

# ── Try to import TraCI ───────────────────────────────────────────────────────
TRACI_AVAILABLE = False
try:
    import traci
    import traci.constants as tc
    TRACI_AVAILABLE = True
except ImportError:
    logger.warning(
        "traci not found. Install SUMO and add its tools/ directory to PYTHONPATH.\n"
        "SUMO integration will be disabled."
    )


# ──────────────────────────────────────────────────────────────────────────────
# SUMO Controller
# ──────────────────────────────────────────────────────────────────────────────

class SUMOController:
    """
    Manages the SUMO simulation lifecycle and vehicle injection.

    Usage
    -----
    ctrl = SUMOController()
    ctrl.start()
    ...
    ctrl.sync(vehicle_count=15)   # sync YOLO count → SUMO
    data = ctrl.read_state()
    ...
    ctrl.stop()
    """

    def __init__(
        self,
        cfg_path:      str   = config.SUMO_CFG,
        binary:        str   = config.SUMO_BINARY,
        port:          int   = config.SUMO_PORT,
        step_length:   float = config.SUMO_STEP_LENGTH,
        route_id:      str   = config.SUMO_ROUTE_ID,
        edge_id:       str   = config.SUMO_EDGE_ID,
    ):
        self._cfg_path    = cfg_path
        self._binary      = binary
        self._port        = port
        self._step_length = step_length
        self._route_id    = route_id
        self._edge_id     = edge_id

        self._process: Optional[subprocess.Popen] = None
        self._connected   = False
        self._step        = 0
        self._injected    = 0          # how many vehicles we've injected
        self._lock        = threading.Lock()

        self.state: Dict = {
            "connected":    False,
            "step":         0,
            "vehicle_ids":  [],
            "vehicle_count":0,
            "avg_speed":    0.0,
            "density":      0.0,
        }

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> bool:
        """Launch SUMO and connect via TraCI. Returns True on success."""
        if not TRACI_AVAILABLE:
            logger.error("TraCI not available – cannot start SUMO.")
            return False

        if not os.path.isfile(self._cfg_path):
            logger.error("SUMO config not found: %s", self._cfg_path)
            return False

        sumo_cmd = [
            self._binary,
            "-c",              self._cfg_path,
            "--remote-port",   str(self._port),
            "--step-length",   str(self._step_length),
            "--no-step-log",
            "--no-warnings",
        ]
        logger.info("Launching SUMO: %s", " ".join(sumo_cmd))
        try:
            self._process = subprocess.Popen(
                sumo_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(2.0)   # give SUMO time to bind port
            traci.init(self._port)
            self._connected = True
            self.state["connected"] = True
            logger.info("SUMO TraCI connected on port %d.", self._port)
            return True
        except Exception as exc:
            logger.error("Failed to start SUMO: %s", exc)
            self._connected = False
            return False

    def stop(self):
        """Close TraCI connection and terminate SUMO process."""
        if self._connected:
            try:
                traci.close()
            except Exception:
                pass
        if self._process:
            try:
                self._process.terminate()
                self._process.wait(timeout=5)
            except Exception:
                pass
        self._connected = False
        self.state["connected"] = False
        logger.info("SUMO stopped.")

    def is_connected(self) -> bool:
        return self._connected

    # ── simulation step ───────────────────────────────────────────────────────

    def step(self):
        """Advance the SUMO simulation by one step."""
        if not self._connected:
            return
        try:
            traci.simulationStep()
            self._step += 1
            self.state["step"] = self._step
        except traci.exceptions.FatalTraCIError as exc:
            logger.error("SUMO TraCI fatal error: %s", exc)
            self._connected = False
            self.state["connected"] = False

    # ── synchronization ───────────────────────────────────────────────────────

    def inject_events(self, num_in: int, num_out: int):
        """
        Inject vehicles for every cross event detected on camera.
        Vehicles are never deleted from SUMO manually, they drive until the end.
        """
        if not self._connected:
            return

        try:
            # Inject IN (route_0)
            for _ in range(num_in):
                self._inject_vehicle(self._route_id)

            # Inject OUT (route_1)
            for _ in range(num_out):
                self._inject_vehicle("route_1")

        except Exception as exc:
            logger.debug("SUMO inject_events error: %s", exc)

    # ── state reading ─────────────────────────────────────────────────────────

    def read_state(self) -> Dict:
        """Read current SUMO simulation state into self.state dict."""
        if not self._connected:
            return self.state
        try:
            ids   = traci.vehicle.getIDList()
            count = len(ids)

            speeds = []
            for vid in ids:
                try:
                    speeds.append(traci.vehicle.getSpeed(vid))
                except Exception:
                    pass

            avg_speed = sum(speeds) / len(speeds) if speeds else 0.0

            # Use the same road segment for the numerator and denominator.
            edge_count = density = speed = wait = None
            try:
                edge_ids = traci.edge.getLastStepVehicleIDs(self._edge_id)
                length = traci.lane.getLength(self._edge_id + "_0")
                edge_count = len(edge_ids)
                if length > 0:
                    density = 1000 * edge_count / length
                if edge_count:
                    speed = traci.edge.getLastStepMeanSpeed(self._edge_id)
                    wait = sum(traci.vehicle.getWaitingTime(v) for v in edge_ids) / edge_count
            except Exception as exc:
                logger.debug("Edge telemetry unavailable: %s", exc)

            self.state.update({
                "vehicle_ids":   list(ids),
                "vehicle_count": count,
                "avg_speed":     avg_speed,
                "density":       density,
                "edge_count":    edge_count,
                "edge_speed_mps": speed,
                "edge_wait_s":   wait,
                "step":          self._step,
                "connected":     True,
            })
        except Exception as exc:
            self.state.update(density=None, edge_count=None, edge_speed_mps=None, edge_wait_s=None)
            logger.debug("SUMO read_state error: %s", exc)

        return self.state

    # ── traffic light control ─────────────────────────────────────────────────

    def set_traffic_light(self, tl_id: str, phase: int):
        """Set traffic light phase (0=green, 2=red typically)."""
        if not self._connected:
            return
        try:
            traci.trafficlight.setPhase(tl_id, phase)
        except Exception as exc:
            logger.debug("TL control error: %s", exc)

    def adapt_traffic_lights_to_congestion(self, level: str):
        """
        Automatically adjust traffic light timing based on congestion level.
        HIGH congestion → extend green phase on main road.
        """
        if not self._connected:
            return
        try:
            tl_ids = traci.trafficlight.getIDList()
            for tl_id in tl_ids:
                phases = traci.trafficlight.getAllProgramLogics(tl_id)
                if not phases:
                    continue
                logic   = phases[0]
                # modify phase durations
                new_phases = []
                for phase_obj in logic.phases:
                    duration = phase_obj.duration
                    if level == "HIGH":
                        # extend green on main, shorten on cross
                        if "G" in phase_obj.state.upper():
                            duration = min(duration * 1.5, 120)
                    elif level == "LOW":
                        duration = max(duration * 0.8, 10)
                    new_phases.append(traci.trafficlight.Phase(
                        duration, phase_obj.state
                    ))
                new_logic = traci.trafficlight.Logic(
                    logic.programID, logic.type,
                    logic.currentPhaseIndex, new_phases
                )
                traci.trafficlight.setProgramLogic(tl_id, new_logic)
        except Exception as exc:
            logger.debug("TL adapt error: %s", exc)

    # ── private helpers ───────────────────────────────────────────────────────

    def _inject_vehicle(self, route_id: str):
        """Add a single vehicle to the simulation on the specified route."""
        vid = f"yolo_veh_{self._injected}"
        self._injected += 1
        try:
            traci.vehicle.add(
                vehID     = vid,
                routeID   = route_id,
                typeID    = "DEFAULT_VEHTYPE",
                depart    = "now",
                departLane= "0",
                departSpeed="max",
            )
        except Exception as exc:
            logger.warning("Vehicle inject error: %s", exc)


# ──────────────────────────────────────────────────────────────────────────────
# Null controller – used when SUMO is disabled or unavailable
# ──────────────────────────────────────────────────────────────────────────────

class NullSUMOController:
    """Drop-in replacement when SUMO integration is disabled."""

    def __init__(self, *args, **kwargs):
        self.state = {"connected": False, "vehicle_count": 0,
                      "avg_speed": 0.0, "density": 0.0, "step": 0}

    def start(self)  -> bool:   return False
    def stop(self):             pass
    def step(self):             pass
    def sync(self, *a, **kw):  pass
    def inject_events(self, *a, **kw): pass
    def read_state(self) -> Dict: return self.state
    def is_connected(self) -> bool: return False
    def set_traffic_light(self, *a, **kw): pass
    def adapt_traffic_lights_to_congestion(self, *a, **kw): pass


def create_sumo_controller() -> "SUMOController | NullSUMOController":
    """Factory – returns real or null controller based on config."""
    if config.SUMO_ENABLED and TRACI_AVAILABLE:
        return SUMOController()
    return NullSUMOController()

class CrossingBatch:
    """Collect frame deltas until the next simulation sync or shutdown."""

    def __init__(self, interval):
        if interval < 1:
            raise ValueError("SUMO_SYNC_INTERVAL must be positive")
        self.interval = interval
        self.incoming = self.outgoing = 0

    def update(self, controller, frame, incoming, outgoing):
        self.incoming += incoming
        self.outgoing += outgoing
        if frame % self.interval:
            return False
        self.flush(controller)
        return True

    def flush(self, controller):
        if not (self.incoming or self.outgoing):
            return False
        controller.inject_events(self.incoming, self.outgoing)
        self.incoming = self.outgoing = 0
        return True
