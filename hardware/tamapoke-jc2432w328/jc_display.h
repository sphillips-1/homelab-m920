#pragma once

#include <Arduino_GFX_Library.h>
#include <TFT_eSPI.h>
#include <Wire.h>

class JcDisplay : public Arduino_GFX {
public:
  JcDisplay() : Arduino_GFX(LCD_WIDTH, LCD_HEIGHT) {}

  bool begin(int32_t) override {
    pixels = static_cast<uint8_t *>(calloc(panelWidth * panelHeight / 2, 3));
    if (!pixels) return false;
    panel.init();
    panel.setRotation(1);
    panel.fillScreen(TFT_BLACK);
    panel.setSwapBytes(true);
    return true;
  }

  void writePixelPreclipped(int16_t x, int16_t y, uint16_t color) override {
    const int index = (y / 2) * panelWidth + x / 2;
    uint8_t *pair = pixels + (index / 2) * 3;
    const uint16_t rgb444 = ((color >> 4) & 0xf00) |
                            ((color >> 3) & 0x0f0) | ((color >> 1) & 0x00f);
    if (index & 1) {
      pair[1] = (pair[1] & 0xf0) | (rgb444 >> 8);
      pair[2] = rgb444 & 0xff;
    } else {
      pair[0] = rgb444 >> 4;
      pair[1] = (pair[1] & 0x0f) | ((rgb444 & 0x0f) << 4);
    }
  }

  void flush() override {
    // Stream small RGB565 strips. The full frame needs only 12 bits per pixel.
    constexpr int stripHeight = 4;
    static_assert(panelHeight % stripHeight == 0, "Strip must divide panel height");
    static uint16_t strip[panelWidth * stripHeight];
    const uint8_t *pair = pixels;
    panel.startWrite();
    for (int y = 0; y < panelHeight; y += stripHeight) {
      for (int i = 0; i < panelWidth * stripHeight; i += 2, pair += 3) {
        strip[i] = expandColor((uint16_t(pair[0]) << 4) | (pair[1] >> 4));
        strip[i + 1] = expandColor((uint16_t(pair[1] & 0x0f) << 8) | pair[2]);
      }
      panel.pushImage(0, y, panelWidth, stripHeight, strip);
    }
    panel.endWrite();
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

  static uint16_t expandColor(uint16_t color) {
    const uint16_t r = color >> 8;
    const uint16_t g = (color >> 4) & 0x0f;
    const uint16_t b = color & 0x0f;
    return ((r << 1 | r >> 3) << 11) |
           ((g << 2 | g >> 2) << 5) | (b << 1 | b >> 3);
  }

  TFT_eSPI panel;
  uint8_t *pixels = nullptr;
};
