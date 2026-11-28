#include "link.h"

bool linkStart(uint32_t) { return false; }
void linkStop() {}
bool linkActive() { return false; }
void linkLoop(uint32_t) {}
void linkSetSelf(int16_t, bool, uint16_t) {}
void linkTouch() {}
uint64_t linkSelfId() { return 0; }
uint8_t linkNearbyCount() { return 0; }
const LinkPeer &linkNearby(uint8_t) { static const LinkPeer none{}; return none; }
bool linkPeerSameMajor(const LinkPeer &) { return false; }
uint8_t linkFriendCount() { return 0; }
void linkFriendsLoad() {}
const LinkFriend &linkFriendAt(uint8_t) { static const LinkFriend none{}; return none; }
bool linkFriendRam(uint8_t) { return false; }
bool linkForget(uint8_t) { return false; }
uint8_t linkPairAsk(uint64_t) { return LINK_ASK_GONE; }
void linkPairAnswer(bool) {}
const LinkPair &linkPairing() { static const LinkPair none{}; return none; }
int linkPairNearby() { return -1; }
const char *linkPairName() { return ""; }
void linkPairClear() {}
void linkSetGameHandler(LinkGameFn) {}
bool linkSendGame(uint8_t, uint8_t, const uint8_t *, uint16_t, bool) { return false; }
int linkFriendNearby(uint8_t) { return -1; }
bool linkFriendTakeDay(uint8_t, uint8_t) { return false; }
void linkInfo() {}
bool linkPairTest() { return false; }
bool linkPingTest(uint16_t, uint16_t) { return false; }
void linkSetVersion(uint8_t, uint8_t) {}
