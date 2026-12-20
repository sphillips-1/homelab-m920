#include <Arduino.h>
#include <ArduinoOTA.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <TFT_eSPI.h>
#include <Preferences.h>  // PlatformIO discovers the OTA dependency here.
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include "../../cyd-ota/ota.h"
#include "../../esp32-monitor/src/health.h"

struct BoardProfile {
  const char *serialTitle;
  const char *hostname;
  const char *setupNetwork;
  const char *page;
};

#ifdef CYD_PET_CAT
constexpr BoardProfile board{"M920 Storage", "m920-storage", "M920-Storage-Setup", "STORAGE"};
#else
constexpr BoardProfile board{"M920 Vitals", "m920-vitals", "M920-Vitals-Setup", "VITALS"};
#endif
constexpr uint8_t guitionBacklightChannel = 0;
constexpr uint8_t guitionBacklightDuty = 102; // 40% of the 8-bit PWM range.
bool guitionBacklightPwm = false;

void setGuitionBacklight(bool on) {
  if (guitionBacklightPwm) ledcWrite(guitionBacklightChannel, on ? guitionBacklightDuty : 0);
  else digitalWrite(TFT_BL, on ? HIGH : LOW);
}

TFT_eSPI tft;
WiFiManager wifi;
constexpr uint16_t bg = 0x0842, muted = 0xAD76, accent = 0x4EBA;
uint32_t lastPoll = 0;
Readings data;
bool online = false;

bool fetchStatus() {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setConnectTimeout(1000);
  http.setTimeout(1500);
  http.useHTTP10(true);
  if (!http.begin("http://192.168.4.27:8091/status")) return false;
  JsonDocument doc;
  bool ok = http.GET() == HTTP_CODE_OK && !deserializeJson(doc, http.getStream());
  http.end();
  if (!ok) return false;
  static uint32_t sample = 0, changed = 0;
  uint32_t stamp = doc["sampled_at"] | 0u;
  if (!stamp) return false;
  if (stamp != sample) {
    sample = stamp;
    changed = millis();
  }
  if (millis() - changed >= 20000) return false;
  data.cpu = doc["cpu"] | -1.f;
  data.temp = doc["temp"] | -1.f;
  data.ram = doc["ram"] | -1.f;
  data.root = doc["disks"]["root"] | -1.f;
  data.media = doc["disks"]["media"] | -1.f;
  data.running = doc["containers"]["running"] | -1;
  data.total = doc["containers"]["total"] | -1;
  data.unhealthy = doc["containers"]["unhealthy"] | -1;
  Serial.printf("M920 %s portrait-r2 sample %lu CPU %.1f media %.1f\n", board.page,
                (unsigned long)stamp, data.cpu, data.media);
  return true;
}

void row(int y, const char *label, float value, bool temp = false) {
  tft.setTextColor(muted, bg);
  tft.drawString(label, 14, y + 4, 2);
  tft.fillRect(120, y, 110, 28, bg);
  tft.setTextColor(TFT_WHITE, bg);
  tft.drawRightString(value < 0 ? String("--") : String(value, 1) + (temp ? " C" : "%"), 226, y, 4);

  uint16_t color = value >= (temp ? 85 : 95) ? TFT_RED :
                   value >= (temp ? 70 : 85) ? TFT_ORANGE : accent;
  tft.fillRect(14, y + 31, 212, 7, 0x2125);
  if (value > 0) tft.fillRect(14, y + 31, int(2.12f * min(value, 100.f)), 7, color);
}

void render() {
  Health health = assess(data, online);
  uint16_t color = health.mood == Mood::Critical ? TFT_RED :
      health.mood == Mood::Healthy ? accent : TFT_ORANGE;
  tft.setTextColor(accent, bg);
  tft.drawString("M920", 14, 8, 4);
  tft.drawRightString(board.page, 226, 13, 2);
  tft.drawFastHLine(14, 43, 212, 0x2125);
#ifdef CYD_PET_CAT
  row(60, "MEDIA DISK", data.media);
  row(133, "SYSTEM DISK", data.root);
  tft.fillRect(0, 193, 240, 86, bg);
  tft.setTextColor(TFT_WHITE, bg);
  String counts = data.running < 0 || data.total < 0 ? String("--") :
      String(data.running) + "/" + String(data.total);
  tft.drawString("Running  " + counts, 14, 203, 2);
  tft.setTextColor(data.unhealthy > 0 ? TFT_RED : muted, bg);
  tft.drawString("Unhealthy  " + (data.unhealthy < 0 ? String("--") :
                      String(data.unhealthy)), 14, 232, 2);
#else
  row(60, "CPU LOAD", data.cpu);
  row(133, "CPU TEMP", data.temp, true);
  row(206, "MEMORY", data.ram);
#endif
  tft.fillRect(0, 280, 240, 40, 0x2125);
  tft.setTextColor(color, 0x2125);
  String footer = health.reason;
  if (WiFi.status() != WL_CONNECTED) footer = "Wi-Fi offline";
  else if (footer == "Media disk filling" || footer == "Media disk nearly full")
    footer = "Media disk " + String(data.media, 1) + "% used";
  else if (footer == "System disk filling" || footer == "System disk nearly full")
    footer = "System disk " + String(data.root, 1) + "% used";
  tft.drawCentreString(footer, 120, 292, 2);
  if (online) Serial.printf("%s footer: %s\n", board.serialTitle, footer.c_str());
}
void setup() {
  Serial.begin(115200);
  cydOta::configureOta(true);
  Serial.printf("%s / JC2432W328\n", board.serialTitle);

  pinMode(0, INPUT_PULLUP);
  pinMode(TFT_BL, OUTPUT);
  tft.init(); tft.setRotation(2);  // Inverted portrait for the rack mounting.
  guitionBacklightPwm = ledcSetup(guitionBacklightChannel, 5000, 8) > 0;
  if (guitionBacklightPwm) ledcAttachPin(TFT_BL, guitionBacklightChannel);
  setGuitionBacklight(true);
  tft.fillScreen(bg);
  WiFi.setHostname(board.hostname);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin();
  wifi.setConfigPortalBlocking(false);
  wifi.setConfigPortalTimeout(180);
  wifi.setDebugOutput(false);
  render();
}
void loop() {
  wifi.process();
  static bool reportedAddress = false;
  if (!reportedAddress && WiFi.status() == WL_CONNECTED) {
    Serial.println("CYD Wi-Fi connected: " + WiFi.localIP().toString());
    reportedAddress = true;
  }
  const bool portalActive = wifi.getConfigPortalActive();
  cydOta::serviceOta(WiFi.status() == WL_CONNECTED, portalActive);
  const uint32_t now = millis();
  static bool portalWasActive = false;
  static uint32_t pressedAt = 0;
  static uint32_t buttonChanged = now;
  static bool sampledDown = false, stableDown = false, screenOn = true;
  const bool down = digitalRead(0) == LOW;
  if (down != sampledDown) {
    sampledDown = down;
    buttonChanged = now;
  }
  if (sampledDown != stableDown && now - buttonChanged >= 40) {
    stableDown = sampledDown;
    if (stableDown) {
      pressedAt = now;
    } else if (now - pressedAt >= 5000) {
      if (!portalActive) {
        setGuitionBacklight(true);
        screenOn = true;
        wifi.startConfigPortal(board.setupNetwork);
        tft.fillScreen(bg);
        tft.setTextColor(TFT_WHITE, bg);
        tft.drawString(String("Join ") + board.setupNetwork, 10, 65, 2);
        tft.drawString("Open 192.168.4.1", 10, 95, 2);
      }
    } else if (!portalActive) {
      screenOn = !screenOn;
      if (screenOn) lastPoll = now - 5000;
      setGuitionBacklight(screenOn);
    }
  }

  if (screenOn && !wifi.getConfigPortalActive()) {
    if (portalWasActive || now - lastPoll >= 5000) {
      if (portalWasActive) tft.fillScreen(bg);
      online = fetchStatus();
      if (!online) data = Readings{};
      render();
      lastPoll = now;
    }
  }
  portalWasActive = wifi.getConfigPortalActive();
  delay(20);
}
