"""
dashboard.py
============
Real-time traffic monitoring dashboard rendered as an OpenCV overlay.

Draws a semi-transparent panel on the video frame showing:
  - FPS
  - Current / In / Out vehicle counts
  - Vehicle rates (per minute)
  - Traffic density (bar)
  - Congestion level badge
  - SUMO connection status
  - ESP32 send status
"""

import cv2
import numpy as np
import time
import math
from typing import Optional, Tuple

import config
from congestion import CongestionState
from utils import put_text_shadow


# ──────────────────────────────────────────────────────────────────────────────
# Dashboard renderer
# ──────────────────────────────────────────────────────────────────────────────

class Dashboard:
    """
    Draws a live HUD overlay on top of the processed video frame.
    All drawing is in-place on the frame numpy array.
    """

    # layout constants
    PANEL_W     = 280
    PANEL_PAD   = 10
    ROW_H       = 22
    PANEL_START = (8, 8)    # top-left of panel (x, y)

    FONT        = cv2.FONT_HERSHEY_SIMPLEX
    FONT_SM     = 0.45
    FONT_MD     = 0.55
    FONT_LG     = 0.80

    def __init__(self, alpha: float = config.DASHBOARD_ALPHA):
        self.alpha           = alpha
        self._sumo_connected = False
        self._esp32_last_ok  = 0.0
        self._start_time     = time.time()

    # ── public ────────────────────────────────────────────────────────────────

    def set_sumo_status(self, connected: bool):
        self._sumo_connected = connected

    def set_esp32_status(self, success: bool):
        if success:
            self._esp32_last_ok = time.time()

    def render(self, frame: np.ndarray, state: CongestionState) -> np.ndarray:
        """
        Draw the dashboard panel on frame (in-place).

        Parameters
        ----------
        frame : BGR numpy array
        state : current CongestionState from CongestionAnalyzer
        """
        h, w = frame.shape[:2]
        px, py = self.PANEL_START

        # calculate panel height dynamically
        rows  = 14
        panel_h = self.PANEL_PAD * 2 + rows * self.ROW_H + 20

        # clamp panel to frame
        panel_x2 = min(px + self.PANEL_W, w)
        panel_y2 = min(py + panel_h, h)

        # ── semi-transparent background ────────────────────────────────────
        overlay = frame.copy()
        cv2.rectangle(overlay, (px, py), (panel_x2, panel_y2),
                      config.COLOR_BG_OVERLAY, cv2.FILLED)
        cv2.addWeighted(overlay, self.alpha, frame, 1 - self.alpha, 0, frame)

        # border
        cv2.rectangle(frame, (px, py), (panel_x2, panel_y2),
                      state.color, 1, cv2.LINE_AA)

        # ── render rows ────────────────────────────────────────────────────
        cx = px + self.PANEL_PAD
        cy = py + self.PANEL_PAD + self.ROW_H

        def row(label: str, value: str,
                label_color=(180, 180, 180),
                value_color=(255, 255, 255)):
            nonlocal cy
            put_text_shadow(frame, label, (cx,       cy), self.FONT_SM, label_color)
            put_text_shadow(frame, value, (cx + 120, cy), self.FONT_SM, value_color)
            cy += self.ROW_H

        # title bar
        put_text_shadow(frame, "TRAFFIC MONITOR",
                        (cx, py + self.PANEL_PAD + 14),
                        self.FONT_MD, (255, 220, 80))
        cy += 6   # extra gap

        row("FPS",          f"{state.fps:.1f}")
        row("Vehicles",     str(state.vehicle_count))
        row("Counted IN",   str(state.count_in))
        row("Counted OUT",  str(state.count_out))
        row("Rate IN",      f"{state.rate_in:.1f} /min")
        row("Rate OUT",     f"{state.rate_out:.1f} /min")
        row("Est. Wait",     f"{state.avg_wait_time:.0f} s")
        row("Congestion",   f"{state.congestion_index:.2f}")

        # ── density bar ────────────────────────────────────────────────────
        put_text_shadow(frame, "Density", (cx, cy), self.FONT_SM, (180, 180, 180))
        cy += self.ROW_H
        bar_w   = self.PANEL_W - self.PANEL_PAD * 2
        bar_h   = 10
        bar_x1  = cx
        bar_y1  = cy - bar_h
        bar_x2  = bar_x1 + bar_w
        bar_y2  = cy
        cv2.rectangle(frame, (bar_x1, bar_y1), (bar_x2, bar_y2), (60, 60, 60), cv2.FILLED)
        fill_w  = int(bar_w * min(state.density, 1.0))
        cv2.rectangle(frame, (bar_x1, bar_y1), (bar_x1 + fill_w, bar_y2),
                      state.color, cv2.FILLED)
        put_text_shadow(frame, f"{state.density*100:.0f}%",
                        (bar_x2 - 32, bar_y2 - 1), 0.38, (220, 220, 220))
        cy += self.ROW_H

        # ── congestion level badge ─────────────────────────────────────────
        badge_label = f"[ {state.level} ]"
        (bw, bh), _ = cv2.getTextSize(badge_label, self.FONT, self.FONT_LG, 2)
        badge_x = cx
        badge_y = cy + bh
        cv2.rectangle(frame,
                      (badge_x - 4, badge_y - bh - 4),
                      (badge_x + bw + 4, badge_y + 4),
                      state.color, cv2.FILLED)
        cv2.putText(frame, badge_label, (badge_x, badge_y),
                    self.FONT, self.FONT_LG, (0, 0, 0), 2, cv2.LINE_AA)
        cy += bh + self.ROW_H

        # ── status indicators ──────────────────────────────────────────────
        sumo_color = (0, 220, 0) if self._sumo_connected else (80, 80, 80)
        esp_ok     = (time.time() - self._esp32_last_ok) < 10
        esp_color  = (0, 220, 0) if esp_ok else (80, 80, 80)

        dot_y = cy - 5
        cv2.circle(frame, (cx + 6,       dot_y), 5, sumo_color, cv2.FILLED)
        put_text_shadow(frame, "SUMO",  (cx + 16,      cy), self.FONT_SM, sumo_color)
        cv2.circle(frame, (cx + 80,     dot_y), 5, esp_color,  cv2.FILLED)
        put_text_shadow(frame, "ESP32", (cx + 90,      cy), self.FONT_SM, esp_color)

        # ── uptime ────────────────────────────────────────────────────────
        uptime = int(time.time() - self._start_time)
        h_up, m_up, s_up = uptime // 3600, (uptime % 3600) // 60, uptime % 60
        put_text_shadow(frame,
                        f"UP {h_up:02d}:{m_up:02d}:{s_up:02d}",
                        (panel_x2 - 90, panel_y2 - 6),
                        0.38, (140, 140, 140))

        return frame

    # ── mini spark-line (optional, drawn in bottom-right) ─────────────────────

    def render_sparkline(
        self,
        frame:   np.ndarray,
        history: list,          # list of float values
        label:   str = "Count",
        color:   Tuple[int,int,int] = (0, 200, 255),
    ) -> np.ndarray:
        """Draw a mini time-series line in the top-right corner."""
        if len(history) < 2:
            return frame
        h, w = frame.shape[:2]
        sw, sh = 160, 50
        sx = w - sw - 10
        sy = 10

        # background
        overlay = frame.copy()
        cv2.rectangle(overlay, (sx, sy), (sx + sw, sy + sh),
                      (20, 20, 20), cv2.FILLED)
        cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, frame)

        vals   = history[-sw:]
        mn, mx = min(vals), max(vals)
        rng    = max(mx - mn, 1)
        pts    = []
        for i, v in enumerate(vals):
            px_ = sx + int(i / len(vals) * sw)
            py_ = sy + sh - int((v - mn) / rng * (sh - 6)) - 3
            pts.append((px_, py_))
        if len(pts) >= 2:
            cv2.polylines(frame, [np.array(pts, np.int32)], False,
                          color, 1, cv2.LINE_AA)

        put_text_shadow(frame, f"{label}: {vals[-1]:.0f}",
                        (sx + 4, sy + 13), 0.38, color)
        return frame
