/*
 * esp32_receiver.ino
 * ==================
 * ESP32 DevKit – Congestion State Receiver
 * ─────────────────────────────────────────
 * Hardware: ESP32 DevKit v1 (30 or 38 pin)
 *
 * ── Features ──────────────────────────────────────────────────────────────
 *   • Joins Wi-Fi (same network as Python host)
 *   • Listens for HTTP POST /congestion  from Python
 *   • Receives JSON:  {"level": "LOW" | "MEDIUM" | "HIGH"}
 *   • Controls 3 LEDs:
 *       GPIO 25 → GREEN  (LOW)
 *       GPIO 26 → YELLOW (MEDIUM)
 *       GPIO 27 → RED    (HIGH)
 *   • Optional buzzer on GPIO 32 (beeps on HIGH only)
 *   • Prints received state to Serial Monitor
 *   • Shows last-received state on boot
 *   • Watchdog: if no update for 30 s → blink all LEDs (signal lost)
 *
 * ── Wiring ────────────────────────────────────────────────────────────────
 *   GPIO 25 → 220Ω resistor → GREEN  LED → GND
 *   GPIO 26 → 220Ω resistor → YELLOW LED → GND
 *   GPIO 27 → 220Ω resistor → RED    LED → GND
 *   GPIO 32 → buzzer (+) → GND (optional)
 *   3.3V / GND → power rails
 *
 * ── Setup ─────────────────────────────────────────────────────────────────
 *   1. Set WIFI_SSID and WIFI_PASS
 *   2. Upload to ESP32 DevKit
 *   3. Open Serial Monitor (115200) → note the IP address
 *   4. Set ESP32_RECEIVER_IP in config.py to that IP
 *
 * ── API ───────────────────────────────────────────────────────────────────
 *   POST http://<ip>/congestion
 *   Body: {"level":"HIGH"}
 *   Response: HTTP 200  "OK"
 */

#include <WiFi.h>
#include <WebServer.h>
#include <ArduinoJson.h>       // Install via Library Manager

// ═══════════════════════════════════════════════════════════════════════════
// USER CONFIGURATION
// ═══════════════════════════════════════════════════════════════════════════
#define WIFI_SSID        "YOUR_WIFI_SSID"
#define WIFI_PASS        "YOUR_WIFI_PASSWORD"
#define HTTP_PORT        80
#define BUZZER_ENABLED   false   // set true if buzzer is connected
// ═══════════════════════════════════════════════════════════════════════════

// ── LED Pins ───────────────────────────────────────────────────────────────
#define LED_GREEN        25
#define LED_YELLOW       26
#define LED_RED          27
#define BUZZER_PIN       32

// ── Watchdog ───────────────────────────────────────────────────────────────
#define WATCHDOG_TIMEOUT_MS  30000UL   // 30 seconds

// ── Globals ────────────────────────────────────────────────────────────────
WebServer server(HTTP_PORT);
String    currentLevel   = "NONE";
unsigned long lastUpdate = 0;
bool      watchdogActive = false;

// ─────────────────────────────────────────────────────────────────────────────
// LED helpers
// ─────────────────────────────────────────────────────────────────────────────
void ledsOff() {
    digitalWrite(LED_GREEN,  LOW);
    digitalWrite(LED_YELLOW, LOW);
    digitalWrite(LED_RED,    LOW);
}

void setLEDs(const String& level) {
    ledsOff();
    if (level == "LOW") {
        digitalWrite(LED_GREEN, HIGH);
        Serial.println("[LED] GREEN → LOW congestion");
    } else if (level == "MEDIUM") {
        digitalWrite(LED_YELLOW, HIGH);
        Serial.println("[LED] YELLOW → MEDIUM congestion");
    } else if (level == "HIGH") {
        digitalWrite(LED_RED, HIGH);
        Serial.println("[LED] RED → HIGH congestion");
        if (BUZZER_ENABLED) {
            tone(BUZZER_PIN, 1000, 200);   // 200 ms beep at 1 kHz
        }
    } else {
        Serial.printf("[LED] Unknown level: %s\n", level.c_str());
    }
}

void blinkAll(int times, int ms) {
    for (int i = 0; i < times; i++) {
        digitalWrite(LED_GREEN,  HIGH);
        digitalWrite(LED_YELLOW, HIGH);
        digitalWrite(LED_RED,    HIGH);
        delay(ms);
        ledsOff();
        delay(ms);
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// HTTP handler: POST /congestion
// ─────────────────────────────────────────────────────────────────────────────
void handleCongestion() {
    if (server.method() != HTTP_POST) {
        server.send(405, "text/plain", "Method Not Allowed");
        return;
    }

    String body = server.arg("plain");
    Serial.printf("[HTTP] Received body: %s\n", body.c_str());

    // Parse JSON
    StaticJsonDocument<128> doc;
    DeserializationError err = deserializeJson(doc, body);
    if (err) {
        Serial.printf("[JSON] Parse error: %s\n", err.c_str());
        server.send(400, "text/plain", "Bad JSON");
        return;
    }

    if (!doc.containsKey("level")) {
        server.send(400, "text/plain", "Missing 'level' key");
        return;
    }

    String level = doc["level"].as<String>();
    level.toUpperCase();

    if (level != "LOW" && level != "MEDIUM" && level != "HIGH") {
        server.send(400, "text/plain", "Invalid level");
        return;
    }

    // Apply state
    currentLevel = level;
    lastUpdate   = millis();
    setLEDs(level);
    server.send(200, "text/plain", "OK");
}

// ─────────────────────────────────────────────────────────────────────────────
// HTTP handler: GET / (status page)
// ─────────────────────────────────────────────────────────────────────────────
void handleRoot() {
    unsigned long ageSec = (millis() - lastUpdate) / 1000;
    String html  = "<html><head><title>ESP32 Traffic Receiver</title></head><body>";
    html        += "<h2>Traffic Congestion Receiver</h2>";
    html        += "<p>Current Level: <strong>" + currentLevel + "</strong></p>";
    html        += "<p>Last update: " + String(ageSec) + " seconds ago</p>";
    html        += "<p>IP: " + WiFi.localIP().toString() + "</p>";
    html        += "<hr><p>POST JSON to /congestion:<br>";
    html        += "<code>{\"level\":\"LOW|MEDIUM|HIGH\"}</code></p>";
    html        += "</body></html>";
    server.send(200, "text/html", html);
}

// ─────────────────────────────────────────────────────────────────────────────
// HTTP handler: GET /status (JSON)
// ─────────────────────────────────────────────────────────────────────────────
void handleStatus() {
    StaticJsonDocument<128> doc;
    doc["level"]         = currentLevel;
    doc["last_update_ms"]= millis() - lastUpdate;
    doc["ip"]            = WiFi.localIP().toString();
    String out;
    serializeJson(doc, out);
    server.send(200, "application/json", out);
}

// ─────────────────────────────────────────────────────────────────────────────
// Wi-Fi connection
// ─────────────────────────────────────────────────────────────────────────────
void connectWiFi() {
    Serial.printf("[WIFI] Connecting to %s", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    unsigned long t0 = millis();
    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
        if (millis() - t0 > 20000) {
            Serial.println("\n[WIFI] Timeout – restarting …");
            ESP.restart();
        }
    }
    Serial.println();
    Serial.print("[WIFI] Connected! IP: ");
    Serial.println(WiFi.localIP());
}

// ─────────────────────────────────────────────────────────────────────────────
// setup()
// ─────────────────────────────────────────────────────────────────────────────
void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.println("\n=== ESP32 Traffic Receiver ===");

    // GPIO setup
    pinMode(LED_GREEN,  OUTPUT);
    pinMode(LED_YELLOW, OUTPUT);
    pinMode(LED_RED,    OUTPUT);
    if (BUZZER_ENABLED) pinMode(BUZZER_PIN, OUTPUT);

    // Startup blink
    blinkAll(3, 150);

    // Wi-Fi
    connectWiFi();

    // HTTP routes
    server.on("/",           HTTP_GET,  handleRoot);
    server.on("/status",     HTTP_GET,  handleStatus);
    server.on("/congestion", HTTP_POST, handleCongestion);

    server.onNotFound([]() {
        server.send(404, "text/plain", "Not Found");
    });

    server.begin();
    Serial.printf("[HTTP] Server on port %d\n", HTTP_PORT);

    // Print config hint
    Serial.println("\n══════════════════════════════════════════");
    Serial.printf("  Set in config.py:\n");
    Serial.printf("  ESP32_RECEIVER_IP   = \"%s\"\n", WiFi.localIP().toString().c_str());
    Serial.printf("  ESP32_RECEIVER_PORT = %d\n", HTTP_PORT);
    Serial.println("══════════════════════════════════════════");

    // Initial state → GREEN
    setLEDs("LOW");
    lastUpdate = millis();
}

// ─────────────────────────────────────────────────────────────────────────────
// loop()
// ─────────────────────────────────────────────────────────────────────────────
void loop() {
    server.handleClient();

    // ── Watchdog: blink all LEDs if no update received ─────────────────────
    if (millis() - lastUpdate > WATCHDOG_TIMEOUT_MS) {
        if (!watchdogActive) {
            watchdogActive = true;
            Serial.println("[WATCHDOG] No update received – signal lost!");
        }
        ledsOff();
        delay(100);
        digitalWrite(LED_RED, HIGH);
        delay(100);
        digitalWrite(LED_RED, LOW);
    } else {
        watchdogActive = false;
    }

    // ── Wi-Fi auto-reconnect ───────────────────────────────────────────────
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WIFI] Disconnected – reconnecting …");
        WiFi.reconnect();
        delay(5000);
    }
}
