#include "rtcbat.h"
#include <sys/time.h>

bool rtcBegin() { return true; }
uint32_t rtcEpoch() { return time(nullptr); }
void rtcSetEpoch(uint32_t epoch) {
  timeval value{static_cast<time_t>(epoch), 0};
  settimeofday(&value, nullptr);
}
bool batBegin() { return false; }
void pmuEnablePanel() {}
void batSetPollMs(uint32_t) {}
int batPercent() { return -1; }
bool batCharging() { return false; }
int batMillivolts() { return 0; }
bool batShouldShutdown() { return false; }
void batPowerOff() {}
bool usbPresent() { return true; }
bool usbPresentNow() { return true; }
void pwrSetup() {}
bool pwrShortPressed() { return false; }
void powerBootLog(uint32_t) {}
void powerReport() { Serial.println("Cat: USB power, software clock"); }
