#include "mailbox.h"

void mailBegin() {}
void mailTick(uint32_t) {}
void mailRefreshFriends() {}
void mailMyBox(MailBox &box) { box = {}; }
bool mailBoxFromWire(const uint8_t *, size_t, MailBox &) { return false; }
size_t mailBoxToWire(const MailBox &, uint8_t *, size_t) { return 0; }
void mailSetFriendBox(uint64_t, const MailBox &) {}
bool mailFriendReady(uint64_t) { return false; }
bool mailSend(uint64_t, MailMsg) { return false; }
uint8_t mailOutCount(uint64_t) { return 0; }
bool mailPeekArrival(MailMsg &) { return false; }
void mailPopArrival() {}
bool mailFakeArrival(const MailMsg &) { return false; }
bool mailTakeRefund(uint8_t &) { return false; }
void mailSyncSoon() {}
void mailSyncCancel() {}
bool mailSyncDue(bool) { return false; }
bool mailSyncWanted() { return false; }
void mailNetSync() {}
uint64_t mailSelf() { return 0; }
void mailInfo() {}
void mailLock() {}
void mailUnlock() {}
