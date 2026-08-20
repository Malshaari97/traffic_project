"""
esp32_sender.py
===============
Sends the current congestion state (LOW / MEDIUM / HIGH)
to the ESP32 receiver device.

Supports two transport modes:
  1. HTTP  – POST to ESP32's built-in web server (default)
  2. Serial – write over USB/UART (useful for development)

Runs in a background thread so it never blocks the video pipeline.
"""

import threading
import time
import logging
import urllib.request
import urllib.error
import json
from typing import Optional

import config

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# ESP32 Sender
# ──────────────────────────────────────────────────────────────────────────────

class ESP32Sender:
    """
    Non-blocking congestion state sender.

    Usage
    -----
    sender = ESP32Sender()
    sender.start()
    sender.send("HIGH")   # non-blocking
    sender.stop()
    """

    def __init__(
        self,
        use_serial:    bool  = config.ESP32_USE_SERIAL,
        ip:            str   = config.ESP32_RECEIVER_IP,
        port:          int   = config.ESP32_RECEIVER_PORT,
        send_interval: float = config.ESP32_SEND_INTERVAL,
        serial_port:   str   = config.SERIAL_PORT,
        baud:          int   = config.SERIAL_BAUD,
    ):
        self._use_serial    = use_serial
        self._ip            = ip
        self._port          = port
        self._send_interval = send_interval
        self._serial_port   = serial_port
        self._baud          = baud

        self._current_level  = "LOW"
        self._last_sent      = ""
        self._last_send_time = 0.0
        self._lock           = threading.Lock()
        self._stop_event     = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # callbacks set by main.py to update dashboard status
        self.on_success: Optional[callable] = None
        self.on_failure: Optional[callable] = None

        self._serial = None
        if use_serial:
            self._open_serial()

    # ── public API ────────────────────────────────────────────────────────────

    def start(self):
        """Start the background sender thread."""
        self._thread = threading.Thread(target=self._sender_loop, daemon=True,
                                        name="ESP32Sender")
        self._thread.start()
        logger.info("ESP32Sender started (mode=%s).",
                    "serial" if self._use_serial else "HTTP")

    def send(self, level: str):
        """Queue a new congestion level for sending (thread-safe, non-blocking)."""
        with self._lock:
            self._current_level = level.upper()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        if self._serial and self._serial.is_open:
            self._serial.close()
        logger.info("ESP32Sender stopped.")

    @property
    def last_sent_level(self) -> str:
        return self._last_sent

    # ── private ───────────────────────────────────────────────────────────────

    def _sender_loop(self):
        while not self._stop_event.is_set():
            time.sleep(0.1)
            now = time.time()
            if now - self._last_send_time < self._send_interval:
                continue

            with self._lock:
                level = self._current_level

            # only send if level changed or interval passed
            if level != self._last_sent or (now - self._last_send_time) > self._send_interval:
                ok = self._do_send(level)
                self._last_send_time = now
                if ok:
                    self._last_sent = level
                    if self.on_success:
                        self.on_success()
                    logger.debug("ESP32 send OK: %s", level)
                else:
                    if self.on_failure:
                        self.on_failure()
                    logger.warning("ESP32 send FAILED for level: %s", level)

    def _do_send(self, level: str) -> bool:
        if self._use_serial:
            return self._send_serial(level)
        return self._send_http(level)

    def _send_http(self, level: str) -> bool:
        """
        POST to  http://<ip>:<port>/congestion
        Body (JSON): {"level": "HIGH"}
        """
        url     = f"http://{self._ip}:{self._port}/congestion"
        payload = json.dumps({"level": level}).encode("utf-8")
        req     = urllib.request.Request(
            url,
            data    = payload,
            headers = {"Content-Type": "application/json"},
            method  = "POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                return resp.status == 200
        except urllib.error.URLError as e:
            logger.debug("HTTP send error: %s", e)
            return False
        except Exception as e:
            logger.debug("HTTP send unexpected error: %s", e)
            return False

    def _send_serial(self, level: str) -> bool:
        """Write '<LEVEL>\n' to the serial port."""
        try:
            import serial  # pyserial
            if self._serial is None or not self._serial.is_open:
                self._open_serial()
            if self._serial and self._serial.is_open:
                msg = f"{level}\n".encode("utf-8")
                self._serial.write(msg)
                return True
            return False
        except Exception as e:
            logger.debug("Serial send error: %s", e)
            return False

    def _open_serial(self):
        try:
            import serial
            self._serial = serial.Serial(self._serial_port, self._baud, timeout=1)
            logger.info("Serial port %s opened at %d baud.",
                        self._serial_port, self._baud)
        except Exception as e:
            logger.warning("Cannot open serial port %s: %s", self._serial_port, e)
            self._serial = None


# ──────────────────────────────────────────────────────────────────────────────
# Standalone test
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.DEBUG)
    sender = ESP32Sender(use_serial=False)
    sender.start()
    for lvl in ["LOW", "MEDIUM", "HIGH", "LOW"]:
        print(f"Sending: {lvl}")
        sender.send(lvl)
        time.sleep(6)
    sender.stop()
