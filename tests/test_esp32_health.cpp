// Compile-only regression tests: every assertion is evaluated by the compiler.
// g++ -std=c++14 -fsyntax-only tests/test_esp32_health.cpp
#include "../hardware/cyd-pets/src/health.h"
constexpr Readings good{20, 40, 45, 30, 50, 8, 10, 0};
static_assert(assess(good, true).mood == Mood::Healthy, "Stopped containers can be intentional");
static_assert(assess(good, false).mood == Mood::Offline, "Cached readings cannot imply online health");
static_assert(assess(Readings{}, true).mood == Mood::Unknown, "Missing metrics are not healthy");
constexpr bool thresholds() {
  Readings r = good;
  r.cpu = 84.9;
  if (assess(r, true).mood != Mood::Healthy) return false;
  r.cpu = 85;
  if (assess(r, true).mood != Mood::Busy) return false;
  r.temp = 70;
  if (assess(r, true).mood != Mood::Warning) return false;
  r.temp = 85;
  if (assess(r, true).mood != Mood::Critical) return false;
  r = good;
  r.unhealthy = 1;
  if (assess(r, true).mood != Mood::Critical) return false;
  r.temp = -1;
  if (assess(r, true).mood != Mood::Critical) return false;
  r = good;
  r.unhealthy = -1;
  if (assess(r, true).mood != Mood::Unknown) return false;
  r.root = 95;
  if (assess(r, true).mood != Mood::Critical) return false;
  r = good;
  r.root = 84.9;
  if (assess(r, true).mood != Mood::Healthy) return false;
  r.root = 85;
  if (assess(r, true).mood != Mood::Warning) return false;
  r.root = 95;
  if (assess(r, true).mood != Mood::Critical) return false;
  r = good;
  r.media = 85;
  if (assess(r, true).mood != Mood::Warning) return false;
  r.media = 95;
  if (assess(r, true).mood != Mood::Critical) return false;
  r = good;
  r.ram = 85;
  if (assess(r, true).mood != Mood::Warning) return false;
  r.ram = 95;
  return assess(r, true).mood == Mood::Critical;
}
static_assert(thresholds(), "Health threshold or alert precedence regression");

int main() { return thresholds() ? 0 : 1; }
