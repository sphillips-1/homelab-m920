#include "audio.h"

void audioBegin() {}
void sfxPlay(uint8_t) {}
void audioSetEnabled(bool) {}
bool audioEnabled() { return false; }
void audioSetVolume(uint8_t) {}
uint8_t audioVolume() { return VOL_LEVELS; }
void audioSetSleeping(bool) {}
bool audioBusy() { return false; }
void audioSetIdle(bool) {}
bool voicePlay(int16_t *, uint32_t) { return false; }
