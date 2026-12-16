import unittest
from unittest.mock import patch
from zipfile import ZipFile

import config
from byte_tracker import ByteTracker
from control_panel import Panel, create_app
from insights import forecast, roads
from reports import export
from tracker import LineCrossingCounter


class ControlTests(unittest.TestCase):
    def test_byte_identity_and_low_score_recovery(self):
        counter = LineCrossingCounter(ByteTracker(.4), 100)
        for cy, confidence in [(95,.95), (98,.95), (101,.25), (104,.96)]:
            counter.update([dict(bbox=[10,cy-30,70,cy+30], class_id=2,
                                 confidence=confidence)])
        self.assertEqual(counter.count_in, 1)
        self.assertEqual(len(counter.get_active_tracks()), 1)
        counter.update([])
        self.assertEqual(counter.get_active_tracks(), [])

    def test_model_warmup_and_gap(self):
        rows = [dict(sec=i, count=18) for i in range(60)]
        self.assertIsNone(forecast(rows[:35]))
        self.assertEqual(forecast(rows), {"level":"MEDIUM", "count":18})
        self.assertIsNone(forecast(rows+[dict(sec=112, count=8)]))

    def test_rising_counts(self):
        rows = [dict(sec=i,count=i) for i in range(60)]
        self.assertAlmostEqual(forecast(rows)["count"], 74, delta=1)

    def test_reports(self):
        panel = Panel()
        pdf = export("pdf", panel.rows, panel.source, panel.tracker)
        self.assertEqual(pdf.read(4), b"%PDF")
        with ZipFile(export("xlsx", panel.rows, "=sample", panel.tracker)) as book:
            self.assertIn(b'J121', book.read("xl/worksheets/sheet2.xml"))
            self.assertIn("xl/charts/chart1.xml", book.namelist())

    def test_panel(self):
        panel = Panel()
        client = create_app(panel).test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/api/state").json["status"], "Preview")
        self.assertEqual(client.post("/stop").status_code, 403)
        self.assertIn(config.SUMO_EDGE_ID, [r["id"] for r in roads()])
        self.assertTrue(client.get("/api/network").json["buildings"])
        self.assertEqual(client.get("/report/pdf").status_code, 200)
        panel.reset("Loading", "test")
        self.assertFalse(panel.rows)
        self.assertIsNone(panel.prediction)
        self.assertEqual(client.get("/report/xlsx").status_code, 409)

    def test_stop_headless(self):
        from main import TrafficMonitor, parse_args
        panel = Panel()
        with patch("main.YOLODetector"), patch("main.TrafficLogger"), \
                patch("main.cv2.destroyAllWindows") as close:
            monitor = TrafficMonitor(parse_args(["--no-sumo", "--no-esp32", "--headless"]), panel)
            monitor.stop()
            monitor.stop()
            close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
