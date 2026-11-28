#include "wifisync.h"

// This footprint build measures the offline game without the fork's web or TLS clients.
bool wifiHasCreds() { return false; }
void wifiPortalStart(bool) {}
bool wifiPortalActive() { return false; }
bool wifiPortalLoop() { return false; }
bool wifiPortalEasy() { return false; }
void wifiPortalStop() {}
bool chessSync(Pet &, ChessReport &) { return false; }
uint32_t chessSyncDay() { return 0; }
void netBegin() {}
void netRadioTake() {}
void netRadioGive() {}
void netSetUsb(bool) {}
void netSetAwake(bool) {}
bool netRadioOn() { return false; }
bool netSleepTake() { return true; }
void netSleepGive() {}
Weather weatherNow() { return {}; }
void weatherRefresh() {}
bool netTimeTake(uint32_t &) { return false; }
uint8_t netPlaceNews() { return 0; }
bool mcpConfigured() { return false; }
bool mcpOnline() { return false; }
uint32_t netStackFree() { return 0; }
bool netTakeCommand(NetCmd &) { return false; }
void netGiveResult(uint32_t, const char *) {}
