#pragma once
#include <Arduino_GFX_Library.h>
#include <TFT_eSPI.h>
#include <Wire.h>
#include "cat_touch_filter.h"

class CatDisplay : public Arduino_GFX {
public:
  CatDisplay() : Arduino_GFX(466, 466) {}

  bool begin(int32_t) override {
    pixels = static_cast<uint8_t *>(calloc(widthPx * heightPx, 1));
    if (!pixels) return false;
    panel.init();
    panel.setRotation(1);
    ledcAttach(27, 5000, 8);
    pinMode(25, OUTPUT);
    digitalWrite(25, LOW);
    delay(10);
    digitalWrite(25, HIGH);
    delay(50);
    return true;
  }

  void setBrightness(uint8_t value) { ledcWrite(27, value); }

  void writePixelPreclipped(int16_t x, int16_t y, uint16_t color) override {
    const uint8_t index = ((color >> 8) & 0xe0) | ((color >> 6) & 0x1c) | ((color >> 3) & 3);
    const unsigned left = x * widthPx / 466;
    const unsigned right = (x + 1) * widthPx / 466;
    const unsigned top = y * heightPx / 466;
    const unsigned bottom = (y + 1) * heightPx / 466;
    // Sample each physical pixel once, retaining the fork's hit-test coordinates.
    if (right != left && bottom != top) pixels[top * widthPx + left] = index;
  }

  void flush(bool = false) override {
    panel.pushImage(0, 0, widthPx, heightPx, pixels, true);
  }

  void snapshot() {
    Serial.printf("SHOT %d %d\n", widthPx, heightPx);
    uint16_t row[widthPx];
    for (int y = 0; y < heightPx; ++y) {
      for (int x = 0; x < widthPx; ++x) {
        const unsigned color = pixels[y * widthPx + x];
        const unsigned r = color >> 5, g = (color >> 2) & 7, b = color & 3;
        row[x] = ((r << 2 | r >> 1) << 11) | ((g << 3 | g) << 5) | (b * 31 / 3);
      }
      Serial.write(reinterpret_cast<const uint8_t *>(row), sizeof(row));
    }
    Serial.flush();
  }

  void touchTrace(bool enabled) { traceEnabled = enabled; }

  bool touchPoint(int16_t &x, int16_t &y) {
    CatTouchPoint raw{}, filtered{};
    const bool down = readTouch(raw.x, raw.y);
    if (!touchFilter.update(down, raw, filtered)) return false;
    if (traceEnabled && millis() - lastFiltered >= 100) {
      lastFiltered = millis();
      Serial.printf("CAT_TOUCH %lu filtered 1 %d %d\n", (unsigned long)lastFiltered, filtered.x, filtered.y);
    }
    x = filtered.x;
    y = filtered.y;
    return true;
  }

private:
  bool readTouch(int16_t &x, int16_t &y) {
    Wire.beginTransmission(uint8_t{0x15});
    Wire.write(0x02);
    const uint8_t status = Wire.endTransmission(false);
    if (status) {
      trace("i2c", status, 0, 0);
      return false;
    }
    const size_t bytes = Wire.requestFrom(uint8_t{0x15}, uint8_t{5});
    if (bytes != 5) {
      trace("length", bytes, 0, 0);
      return false;
    }
    const unsigned fingers = Wire.read();
    const unsigned xHigh = Wire.read(), xLow = Wire.read(), yHigh = Wire.read(), yLow = Wire.read();
    const int rawX = ((xHigh & 15) << 8) | xLow;
    const int rawY = ((yHigh & 15) << 8) | yLow;
    trace("report", fingers & 15, rawX, rawY);
    const int px = rawY;
    const int py = heightPx - 1 - rawX;
    if (!(fingers & 15) || px >= widthPx || py < 0 || py >= heightPx) return false;
    x = px * 466 / widthPx;
    y = py * 466 / heightPx;
    return true;
  }

  static constexpr int widthPx = 320, heightPx = 240;
  void trace(const char *kind, unsigned value, unsigned x, unsigned y) {
    if (!traceEnabled || millis() - lastTrace < 100) return;
    lastTrace = millis();
    Serial.printf("CAT_TOUCH %lu %s %u %u %u\n", (unsigned long)lastTrace, kind, value, x, y);
  }

  bool traceEnabled = false;
  uint32_t lastTrace = 0, lastFiltered = 0;
  CatTouchFilter touchFilter;
  TFT_eSPI panel;
  uint8_t *pixels = nullptr;
};
