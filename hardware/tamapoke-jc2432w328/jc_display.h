#pragma once

#include <Arduino_GFX_Library.h>
#include <TFT_eSPI.h>
#include <Wire.h>

class JcDisplay : public Arduino_GFX {
public:
  JcDisplay() : Arduino_GFX(LCD_WIDTH, LCD_HEIGHT) {}

  bool begin(int32_t) override {
    pixels = static_cast<uint8_t *>(calloc(panelWidth * panelHeight, sizeof(uint8_t)));
    if (!pixels) {
      Serial.printf("Ant framebuffer allocation failed: %u bytes requested, %u free\n",
                    unsigned(panelWidth * panelHeight), unsigned(ESP.getFreeHeap()));
      return false;
    }
    panel.init();
    panel.setRotation(1);
    panel.fillScreen(TFT_BLACK);

    return true;
  }

  void writePixelPreclipped(int16_t x, int16_t y, uint16_t color) override {
    // Convert the RGB565 drawing color to the panel library's RGB332 format.
    pixels[(y / 2) * panelWidth + x / 2] =
        ((color >> 8) & 0xe0) | ((color >> 6) & 0x1c) | ((color >> 3) & 0x03);
  }

  void flush() override {
    panel.pushImage(0, 0, panelWidth, panelHeight, pixels, true);
    if (!frameReported) {
      Serial.printf("Ant display: first frame %dx%d RGB332\n", panelWidth, panelHeight);
      frameReported = true;
    }
  }

  int16_t touchPoint(int16_t *x, int16_t *y) {
#if defined(JC_TOUCH_RESISTIVE)
    uint16_t rawX, rawY;
    if (panel.getTouchRawZ() < 350) return 0;
    panel.getTouchRaw(&rawX, &rawY);
    const int px = map(rawY, 250, 3850, 0, panelWidth - 1);
    const int py = map(rawX, 3850, 250, 0, panelHeight - 1);
#else
    constexpr uint8_t address = 0x15;
    Wire.beginTransmission(address);
    Wire.write(0x02);
    if (Wire.endTransmission(false) || Wire.requestFrom(address, uint8_t{5}) != 5) return 0;
    const uint8_t fingers = Wire.read();
    const uint8_t xHigh = Wire.read();
    const uint8_t xLow = Wire.read();
    const uint8_t yHigh = Wire.read();
    const uint8_t yLow = Wire.read();
    if ((fingers & 0x0f) == 0) return 0;
    const int px = ((yHigh & 0x0f) << 8) | yLow;
    const int py = panelHeight - 1 - (((xHigh & 0x0f) << 8) | xLow);
#endif
    if (px < 0 || px >= panelWidth || py < 0 || py >= panelHeight) return 0;
    *x = 2 * px;
    *y = 2 * py;
    return 1;
  }

private:
  static constexpr int panelWidth = 320;
  static constexpr int panelHeight = 240;
  static_assert(LCD_WIDTH == 2 * panelWidth && LCD_HEIGHT == 2 * panelHeight,
                "TamaPoke coordinates must map to the full panel");

  TFT_eSPI panel;
  uint8_t *pixels = nullptr;
  bool frameReported = false;
};
