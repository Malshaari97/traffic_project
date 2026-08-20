/*
 * esp32_cam_stream.ino
 * ====================
 * ESP32-CAM MJPEG Video Streamer
 * ──────────────────────────────
 * Hardware: AI Thinker ESP32-CAM module
 * Board:    "AI Thinker ESP32-CAM" (install via Board Manager)
 *
 * ── Features ──────────────────────────────────────────────────────────────
 *   • Connects to Wi-Fi
 *   • Starts a CameraWebServer on port 81
 *   • Serves MJPEG stream at  http://<IP>:81/stream
 *   • Prints stream URL to Serial Monitor
 *   • Reconnects Wi-Fi automatically if connection drops
 *   • Status LED on GPIO 33 (built-in on AI Thinker)
 *
 * ── Setup ─────────────────────────────────────────────────────────────────
 *   1. Install Arduino IDE 2.x
 *   2. Add ESP32 board URL in Preferences:
 *      https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
 *   3. Install "esp32" board package by Espressif Systems
 *   4. Select: Tools → Board → "AI Thinker ESP32-CAM"
 *   5. Select: Tools → Port → your COM port
 *   6. Set WIFI_SSID and WIFI_PASS below
 *   7. Upload (hold IO0 button during upload on some boards)
 *   8. Open Serial Monitor at 115200 baud → copy stream URL
 *
 * ── Python config ─────────────────────────────────────────────────────────
 *   In config.py:
 *     VIDEO_SOURCE_MODE = "esp32"
 *     ESP32_STREAM_URL  = "http://192.168.x.x:81/stream"
 *
 * ── IMPORTANT ─────────────────────────────────────────────────────────────
 *   The "CameraWebServer" example must be included in the build.
 *   It is bundled with the Espressif ESP32 Arduino library.
 */

#include "esp_camera.h"
#include "esp_http_server.h"
#include <WiFi.h>
#include <WiFiClient.h>

// ═══════════════════════════════════════════════════════════════════════════
// USER CONFIGURATION – edit these before uploading
// ═══════════════════════════════════════════════════════════════════════════
#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASS       "YOUR_WIFI_PASSWORD"
#define STREAM_PORT     81
#define FRAME_SIZE      FRAMESIZE_VGA   // QQVGA, QVGA, VGA, SVGA, XGA, UXGA
#define JPEG_QUALITY    12              // 0-63, lower = better quality
#define FRAME_BUF_COUNT 2              // frame buffer count (1 or 2)
// ═══════════════════════════════════════════════════════════════════════════

// ── AI Thinker ESP32-CAM pin map ──────────────────────────────────────────
#define PWDN_GPIO_NUM   32
#define RESET_GPIO_NUM  -1
#define XCLK_GPIO_NUM    0
#define SIOD_GPIO_NUM   26
#define SIOC_GPIO_NUM   27
#define Y9_GPIO_NUM     35
#define Y8_GPIO_NUM     34
#define Y7_GPIO_NUM     39
#define Y6_GPIO_NUM     36
#define Y5_GPIO_NUM     21
#define Y4_GPIO_NUM     19
#define Y3_GPIO_NUM     18
#define Y2_GPIO_NUM      5
#define VSYNC_GPIO_NUM  25
#define HREF_GPIO_NUM   23
#define PCLK_GPIO_NUM   22

// Built-in LED (GPIO 33 on AI Thinker – active LOW)
#define LED_GPIO        33

// ── Global server handle ──────────────────────────────────────────────────
httpd_handle_t stream_httpd = NULL;

// ─────────────────────────────────────────────────────────────────────────────
// MJPEG multipart boundary
// ─────────────────────────────────────────────────────────────────────────────
#define PART_BOUNDARY "123456789000000000000987654321"
static const char* _STREAM_CONTENT_TYPE =
    "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* _STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char* _STREAM_PART =
    "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

// ─────────────────────────────────────────────────────────────────────────────
// Stream handler – serves continuous MJPEG
// ─────────────────────────────────────────────────────────────────────────────
static esp_err_t stream_handler(httpd_req_t* req) {
    camera_fb_t* fb     = NULL;
    esp_err_t    res    = ESP_OK;
    char         part_buf[64];

    res = httpd_resp_set_type(req, _STREAM_CONTENT_TYPE);
    if (res != ESP_OK) return res;

    // Disable connection timeout for streaming
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");

    while (true) {
        fb = esp_camera_fb_get();
        if (!fb) {
            Serial.println("[CAM] Frame capture failed");
            res = ESP_FAIL;
            break;
        }

        // Boundary
        res = httpd_resp_send_chunk(req, _STREAM_BOUNDARY,
                                    strlen(_STREAM_BOUNDARY));
        if (res != ESP_OK) {
            esp_camera_fb_return(fb);
            break;
        }

        // Part header with Content-Length
        size_t hlen = snprintf(part_buf, sizeof(part_buf),
                               _STREAM_PART, fb->len);
        res = httpd_resp_send_chunk(req, part_buf, hlen);
        if (res != ESP_OK) {
            esp_camera_fb_return(fb);
            break;
        }

        // JPEG frame data
        res = httpd_resp_send_chunk(req, (const char*)fb->buf, fb->len);
        esp_camera_fb_return(fb);
        if (res != ESP_OK) break;
    }
    return res;
}

// ─────────────────────────────────────────────────────────────────────────────
// Root handler – simple HTML status page
// ─────────────────────────────────────────────────────────────────────────────
static esp_err_t index_handler(httpd_req_t* req) {
    String html = "<html><head><title>ESP32-CAM</title></head><body>"
                  "<h2>ESP32-CAM Traffic Stream</h2>"
                  "<p><a href='/stream'>View Stream</a></p>"
                  "<img src='/stream' width='640' height='480'/>"
                  "</body></html>";
    httpd_resp_set_type(req, "text/html");
    httpd_resp_send(req, html.c_str(), html.length());
    return ESP_OK;
}

// ─────────────────────────────────────────────────────────────────────────────
// Start HTTP server
// ─────────────────────────────────────────────────────────────────────────────
void startCameraServer() {
    httpd_config_t config    = HTTPD_DEFAULT_CONFIG();
    config.server_port       = STREAM_PORT;
    config.max_open_sockets  = 4;
    config.recv_wait_timeout = 10;
    config.send_wait_timeout = 10;

    httpd_uri_t stream_uri = {
        .uri      = "/stream",
        .method   = HTTP_GET,
        .handler  = stream_handler,
        .user_ctx = NULL,
    };
    httpd_uri_t index_uri = {
        .uri      = "/",
        .method   = HTTP_GET,
        .handler  = index_handler,
        .user_ctx = NULL,
    };

    if (httpd_start(&stream_httpd, &config) == ESP_OK) {
        httpd_register_uri_handler(stream_httpd, &index_uri);
        httpd_register_uri_handler(stream_httpd, &stream_uri);
        Serial.println("[SERVER] HTTP server started");
    } else {
        Serial.println("[SERVER] Failed to start HTTP server!");
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Camera initialisation
// ─────────────────────────────────────────────────────────────────────────────
bool initCamera() {
    camera_config_t config;
    config.ledc_channel  = LEDC_CHANNEL_0;
    config.ledc_timer    = LEDC_TIMER_0;
    config.pin_d0        = Y2_GPIO_NUM;
    config.pin_d1        = Y3_GPIO_NUM;
    config.pin_d2        = Y4_GPIO_NUM;
    config.pin_d3        = Y5_GPIO_NUM;
    config.pin_d4        = Y6_GPIO_NUM;
    config.pin_d5        = Y7_GPIO_NUM;
    config.pin_d6        = Y8_GPIO_NUM;
    config.pin_d7        = Y9_GPIO_NUM;
    config.pin_xclk      = XCLK_GPIO_NUM;
    config.pin_pclk      = PCLK_GPIO_NUM;
    config.pin_vsync     = VSYNC_GPIO_NUM;
    config.pin_href      = HREF_GPIO_NUM;
    config.pin_sccb_sda  = SIOD_GPIO_NUM;
    config.pin_sccb_scl  = SIOC_GPIO_NUM;
    config.pin_pwdn      = PWDN_GPIO_NUM;
    config.pin_reset     = RESET_GPIO_NUM;
    config.xclk_freq_hz  = 20000000;
    config.pixel_format  = PIXFORMAT_JPEG;
    config.grab_mode     = CAMERA_GRAB_WHEN_EMPTY;
    config.fb_location   = CAMERA_FB_IN_PSRAM;
    config.frame_size    = FRAME_SIZE;
    config.jpeg_quality  = JPEG_QUALITY;
    config.fb_count      = FRAME_BUF_COUNT;

    // Higher quality if PSRAM available
    if (psramFound()) {
        config.jpeg_quality = 10;
        config.fb_count     = 2;
        config.grab_mode    = CAMERA_GRAB_LATEST;
        Serial.println("[CAM] PSRAM found – high quality mode");
    } else {
        config.frame_size  = FRAMESIZE_SVGA;
        config.fb_location = CAMERA_FB_IN_DRAM;
        Serial.println("[CAM] No PSRAM – using DRAM mode");
    }

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        Serial.printf("[CAM] Init failed: 0x%x\n", err);
        return false;
    }

    // Image quality tuning
    sensor_t* s = esp_camera_sensor_get();
    if (s != NULL) {
        s->set_brightness(s, 0);
        s->set_contrast(s, 0);
        s->set_saturation(s, 0);
        s->set_sharpness(s, 0);
        s->set_noise_reduction_level(s, 2);
        s->set_hmirror(s, 0);
        s->set_vflip(s, 0);
        s->set_awb_gain(s, 1);
        s->set_whitebal(s, 1);
        s->set_exposure_ctrl(s, 1);
        s->set_aec2(s, 0);
        s->set_ae_level(s, 0);
    }
    Serial.println("[CAM] Camera initialised successfully");
    return true;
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
        if (millis() - t0 > 30000) {
            Serial.println("\n[WIFI] Timeout – restarting …");
            ESP.restart();
        }
    }
    Serial.println();
    Serial.println("[WIFI] Connected!");
    Serial.print("[WIFI] IP Address: ");
    Serial.println(WiFi.localIP());
}

// ─────────────────────────────────────────────────────────────────────────────
// setup()
// ─────────────────────────────────────────────────────────────────────────────
void setup() {
    Serial.begin(115200);
    Serial.setDebugOutput(true);
    Serial.println("\n\n=== ESP32-CAM Traffic Monitor ===");

    // Status LED
    pinMode(LED_GPIO, OUTPUT);
    digitalWrite(LED_GPIO, LOW);   // ON (active-low)

    // Camera
    if (!initCamera()) {
        Serial.println("[ERROR] Camera init failed – halting.");
        while (true) {
            digitalWrite(LED_GPIO, HIGH);
            delay(200);
            digitalWrite(LED_GPIO, LOW);
            delay(200);
        }
    }

    // Wi-Fi
    connectWiFi();

    // HTTP server
    startCameraServer();

    // Print stream URL
    Serial.println("\n══════════════════════════════════");
    Serial.print("  STREAM URL → http://");
    Serial.print(WiFi.localIP());
    Serial.printf(":%d/stream\n", STREAM_PORT);
    Serial.println("══════════════════════════════════");
    Serial.println("Copy this URL into config.py:");
    Serial.printf("  ESP32_STREAM_URL = \"http://%s:%d/stream\"\n",
                  WiFi.localIP().toString().c_str(), STREAM_PORT);

    // LED off = ready
    digitalWrite(LED_GPIO, HIGH);
}

// ─────────────────────────────────────────────────────────────────────────────
// loop() – maintain Wi-Fi connection
// ─────────────────────────────────────────────────────────────────────────────
void loop() {
    // Auto-reconnect Wi-Fi if dropped
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WIFI] Disconnected – reconnecting …");
        digitalWrite(LED_GPIO, LOW);  // blink = reconnecting
        WiFi.reconnect();
        delay(5000);
        if (WiFi.status() == WL_CONNECTED) {
            Serial.print("[WIFI] Reconnected: ");
            Serial.println(WiFi.localIP());
            digitalWrite(LED_GPIO, HIGH);
        }
    }
    delay(10000);  // check every 10 seconds
}
