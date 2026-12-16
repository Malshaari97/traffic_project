"""Offline tests plus an optional headless SUMO integration check."""
import csv
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import config
import sumo_controller as sc
from congestion import CongestionState
from logger import TrafficLogger
from compare_runs import sessions, average


class EditionTests(unittest.TestCase):
    def test_partial_and_full_batches(self):
        controller = Mock()
        batch = sc.CrossingBatch(3)
        self.assertFalse(batch.update(controller, 1, 2, 0))
        batch.update(controller, 2, 0, 1)
        controller.inject_events.assert_not_called()
        self.assertTrue(batch.update(controller, 3, 1, 1))
        controller.inject_events.assert_called_once_with(3, 2)
        batch.update(controller, 4, 0, 1)
        batch.flush(controller)
        batch.flush(controller)
        controller.inject_events.assert_called_with(0, 1)
        self.assertEqual(controller.inject_events.call_count, 2)

    def test_compare_sessions(self):
        rows = [dict(elapsed_s=t, count_in=0, count_out=0, fps=f)
                for t, f in [(1, "20"), (2, "30"), (1, "10")]]
        first, second = sessions(rows)
        self.assertEqual(average(first, "fps"), "25.00")
        self.assertEqual(average(second, "sumo_edge_wait_s"), "-")

    def test_default_interval(self):
        controller = Mock()
        batch = sc.CrossingBatch(1)
        batch.update(controller, 1, 1, 0)
        batch.update(controller, 2, 0, 0)
        controller.inject_events.assert_called_once_with(1, 0)
        with self.assertRaises(ValueError):
            sc.CrossingBatch(0)

    @patch.object(sc, "traci", create=True)
    def test_edge_metrics(self, api):
        ctrl = sc.SUMOController()
        ctrl._connected = True
        api.vehicle.getIDList.return_value = ["a", "b", "elsewhere"]
        api.vehicle.getSpeed.return_value = 5
        api.edge.getLastStepVehicleIDs.return_value = ["a", "b"]
        api.edge.getLastStepMeanSpeed.return_value = 4
        api.vehicle.getWaitingTime.side_effect = [0, 6]
        api.lane.getLength.return_value = 100
        state = ctrl.read_state()
        self.assertEqual(state["vehicle_count"], 3)
        self.assertEqual(state["density"], 20)
        self.assertEqual(state["edge_speed_mps"], 4)
        self.assertEqual(state["edge_wait_s"], 3)
        api.edge.getLastStepVehicleIDs.return_value = []
        self.assertEqual(ctrl.read_state()["density"], 0)
        self.assertIsNone(state["edge_speed_mps"])
        api.edge.getLastStepVehicleIDs.side_effect = RuntimeError()
        self.assertIsNone(ctrl.read_state()["density"])

    def test_log_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.csv"
            log = TrafficLogger(str(path))
            simulation = {"density": 20}
            log.log(CongestionState(), simulation)
            simulation["density"] = 50
            log._flush_pending()
            log.log(CongestionState())
            log.stop()
            with path.open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["sumo_edge_veh_km"] for r in rows], ["20", ""])

    @unittest.skipUnless(sc.TRACI_AVAILABLE and shutil.which("sumo"), "Requires SUMO and TraCI")
    def test_bundled_map(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(config.SUMO_CFG)
            shutil.copytree(cfg.parent, Path(folder) / "map")
            api = sc.traci
            api.start(["sumo", "-c", str(Path(folder) / "map" / cfg.name),
                       "--no-warnings", "--verbose", "false", "--duration-log.disable"])
            try:
                ctrl = sc.SUMOController()
                ctrl._connected = True
                ctrl.inject_events(1, 1)
                ctrl.step()
                state = ctrl.read_state()
                self.assertGreaterEqual(state["vehicle_count"], 2)
                for i in range(2):
                    self.assertIn(f"yolo_veh_{i}", state["vehicle_ids"])
                    self.assertGreater(len(api.vehicle.getRoute(f"yolo_veh_{i}")), 1)
                count = api.edge.getLastStepVehicleNumber(config.SUMO_EDGE_ID)
                self.assertGreater(count, 0)
                self.assertLess(count, state["vehicle_count"])
                length = api.lane.getLength(config.SUMO_EDGE_ID + "_0")
                self.assertAlmostEqual(state["density"], count * 1000 / length)
                self.assertIsNotNone(state["edge_wait_s"])
                self.assertIsNotNone(state["edge_speed_mps"])
            finally:
                api.close()


if __name__ == "__main__":
    unittest.main()
