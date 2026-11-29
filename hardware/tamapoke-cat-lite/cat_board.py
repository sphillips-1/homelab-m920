"""Adapt the pinned Cat Lite sketch to Cat's original ESP32 hardware."""

from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent


def configure(checkout, ota=True):
    def edit(name, old, new):
        path = checkout / name
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise ValueError(f"Unexpected source for {name}: {old[:70]}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def replace_range(name, start, end, replacement):
        path = checkout / name
        text = path.read_text(encoding="utf-8")
        left = text.index(start)
        right = text.index(end, left)
        path.write_text(text[:left] + replacement + text[right:], encoding="utf-8")

    for name in ("rtcbat", "audio"):
        shutil.copyfile(HERE / f"cat_{name}.cpp", checkout / f"{name}.cpp")
    for name in ("cat_display.h", "cat_touch_filter.h"):
        shutil.copyfile(HERE / name, checkout / name)
    shutil.copyfile(HERE.parent / "cyd-ota" / "ota.h", checkout / "cyd_ota.h")
    edit("pin_config.h", "#define IIC_SDA 15", "#define IIC_SDA 33")
    edit("pin_config.h", "#define IIC_SCL 14", "#define IIC_SCL 32")

    edit("TamaPoke.ino", '#include "TouchDrvCSTXXX.hpp"', '#include "cat_display.h"')
    replace_range("TamaPoke.ino", "Arduino_DataBus *bus", "// fuente CJK", '''CatDisplay catDisplay;
Arduino_GFX *gfx = &catDisplay;
void catOtaLoop();

''')
    replace_range("TamaPoke.ino", "  touch.setPins(", "  pet.begin();", "")
    edit("TamaPoke.ino", '  if (!gfx->begin(80000000)) Serial.println("gfx->begin() fallo");', '''  if (!gfx->begin(40000000)) {
    Serial.println("Cat display allocation failed");
    netBegin();
    for (;;) { catOtaLoop(); delay(20); }
  }''')
    edit("TamaPoke.ino", "void loop() {", """void loop() {
  static bool reported = false;
  if (!reported) {
    Serial.println("Cat Lite touch diagnostic ready");
    reported = true;
  }
  catOtaLoop();""")
    replace_range("console.ino", '  } else if (line == "SHOT")', '  } else if (line.startsWith("MCPURL "))', '''  } else if (line == "SHOT") {
    render();
    catDisplay.snapshot();
    Serial.println("DONE");
''')
    edit("console.ino", '  } else if (line == "TOUCHLOG") {', '''  } else if (line == "TOUCHRAW ON" || line == "TOUCHRAW OFF") {
    catDisplay.touchTrace(line == "TOUCHRAW ON");
    Serial.println("DONE");
  } else if (line == "TOUCHLOG") {''')
    for name in ("TamaPoke.ino", "console.ino"):
        path = checkout / name
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(line for line in lines if "Serial.setTxTimeoutMs" not in line), encoding="utf-8")
    path = checkout / "TamaPoke.ino"
    path.write_text(path.read_text(encoding="utf-8").replace("panel->setBrightness", "catDisplay.setBrightness"), encoding="utf-8")
    replace_range("touch.ino", "  if (!gTouchIrq && !wasPressed)", "  if (pressed && !wasPressed)", '''  int16_t x = 0, y = 0;
  bool pressed = catDisplay.touchPoint(x, y);

''')

    edit("TamaPoke.ino", '''  { 140, 390, SPR_ICON_FOOD },   // comer
  { 202, 404, SPR_ICON_PLAY },   // jugar
  { 264, 404, SPR_ICON_LIGHT },  // luz
  { 326, 390, SPR_ICON_CLEAN },  // bano''', '''  { 45, 160, SPR_ICON_FOOD },
  { 45, 260, SPR_ICON_PLAY },
  { 421, 160, SPR_ICON_LIGHT },
  { 421, 260, SPR_ICON_CLEAN },''')
    edit("TamaPoke.ino", "#define BTN_HALF 26", "constexpr int careHalfWidth = 38, careHalfHeight = 37;\n#define BTN_HALF 26")
    edit("touch.ino", "    if (dx * dx + dy * dy <= BTN_HIT * BTN_HIT) {",
         "    if (abs(dx) < careHalfWidth && abs(dy) < careHalfHeight) {")
    replace_range("pet_anim.ino", "void drawButtons()", "const char *eggMsg()", '''void drawButtons() {
  static const char *const labels[] = {"Feed", "Play", "Light", "Clean"};
  for (int i = 0; i < 4; ++i) {
    if ((pet.sleeping && i != 2) || (pet.sick && i == 1)) continue;
    const int x = buttons[i].cx, y = buttons[i].cy;
    gfx->fillRoundRect(x - careHalfWidth, y - careHalfHeight,
                       2 * careHalfWidth, 2 * careHalfHeight, 10, UI_WHITE);
    drawMap(buttons[i].icon, 16, x - 16, y - 30, 2, false);
    gfx->setTextColor(UI_INK);
    setSize(2);
    setCur(x - textW(labels[i], 2) / 2, y + 9);
    printT(labels[i]);
  }
}

''')

    for name in ("sdmon.cpp", "farm.cpp", "backup.cpp", "memoir.cpp"):
        path = checkout / name
        path.write_text(path.read_text(encoding="utf-8").replace("SD_MMC", "SD"), encoding="utf-8")
    replace_range("sdmon.cpp", "  SD.setPins(", "  if (sdReady)", '''  static SPIClass sdBus(VSPI);
  sdBus.begin(18, 19, 23, 5);
  sdReady = SD.begin(5, sdBus, 10000000, "/sdcard", 5, false);
  if (!sdReady) sdReady = SD.begin(5, sdBus, 4000000, "/sdcard", 5, false);
''')
    replace_range("sdmon.cpp", "void SdThumbs::unload()", "bool sdBegin()", '''void SdThumbs::unload() {
  loaded = false;
  count = 0;
  size = 0;
}

bool SdThumbs::load() {
  unload();
  if (!sdReady) return false;
  File file = SD.open("/mons/thumbs.bin", FILE_READ);
  uint8_t header[6];
  if (!file || file.read(header, sizeof(header)) != sizeof(header) ||
      memcmp(header, "TPTH", 4) != 0) return false;
  const uint16_t entries = header[4] | (uint16_t(header[5]) << 8);
  if (!entries || entries > 1025 || 6 + 4UL * entries > file.size()) return false;
  count = entries;
  size = file.size();
  loaded = true;
  return true;
}

const uint8_t *SdThumbs::get(int16_t dex) const {
  if (!loaded || dex < 1 || dex > count) return nullptr;
  File file = SD.open("/mons/thumbs.bin", FILE_READ);
  uint32_t offset;
  if (!file || !file.seek(6 + 4UL * (dex - 1)) ||
      file.read(reinterpret_cast<uint8_t *>(&offset), sizeof(offset)) != sizeof(offset) ||
      offset < 6 + 4UL * count || offset > size - 3 ||
      !file.seek(offset) || file.read(thumb, 3) != 3) return nullptr;
  const unsigned width = thumb[0], height = thumb[1], colors = thumb[2];
  if (!width || !height || width > 40 || height > 40) return nullptr;
  const unsigned paletteEnd = 3 + 2 * colors;
  const unsigned bytes = paletteEnd + width * height;
  if (bytes > size - offset || file.read(thumb + 3, bytes - 3) != bytes - 3) return nullptr;
  for (unsigned i = paletteEnd; i < bytes; ++i) {
    if (thumb[i] != 255 && thumb[i] >= colors) return nullptr;
  }
  return thumb;
}

''')
    path = checkout / "sdmon.h"
    text = path.read_text(encoding="utf-8")
    left = text.index("struct SdThumbs {")
    text = text[:left] + text[left:].replace("  uint8_t *data = nullptr;", "  mutable uint8_t thumb[3 + 255 * 2 + 40 * 40];", 1)
    path.write_text(text, encoding="utf-8")

    for name in ("farm.cpp", "farm_ui.ino", "gyms.ino", "fun.ino", "backup.cpp"):
        path = checkout / name
        path.write_text(path.read_text(encoding="utf-8").replace("ps_malloc(", "malloc("), encoding="utf-8")

    edit("i18n.h", "#define LANG_IS_CJK(l) ((l) == LANG_ZH)", "#define LANG_IS_CJK(l) false")
    edit("i18n.cpp", "gLang = (v < LANG_COUNT) ? (Lang)v : LANG_DEFAULT;", "gLang = LANG_EN;")
    edit("i18n.cpp", "  gLang = l;", "  gLang = LANG_EN;")
    for name in ("sdmon.cpp", "farm.cpp", "backup.cpp"):
        path = checkout / name
        text = path.read_text(encoding="utf-8")
        if "SPIClass" in text and "#include <SPI.h>" not in text:
            path.write_text(text.replace("#include <SD.h>", "#include <SD.h>\n#include <SPI.h>"), encoding="utf-8")

    source = checkout / "wifisync.cpp"
    if not ota:
        with source.open("a", encoding="utf-8") as file:
            file.write("\nvoid catOtaLoop() {}\n")
        return
    text = source.read_text(encoding="utf-8").replace('#include "wifisync.h"', '''#include "wifisync.h"
#include "cyd_ota.h"
void catOtaLoop() { cydOta::serviceOta(WiFi.status() == WL_CONNECTED, false); }''')
    text = text.replace("void netBegin() {}", '''void netBegin() {
  cydOta::configureOta(true);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin();
}''')
    text = text.replace("bool netRadioOn() { return false; }", "bool netRadioOn() { return WiFi.getMode() != WIFI_OFF; }")
    text = text.replace("bool netSleepTake() { return true; }", "bool netSleepTake() { return false; }")
    source.write_text(text, encoding="utf-8")
