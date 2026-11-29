#pragma once
#include <stdint.h>

struct CatTouchPoint {
  int16_t x, y;
};

class CatTouchFilter {
public:
  bool update(bool down, CatTouchPoint sample, CatTouchPoint &result) {
    if (!down) {
      if (pending) {
        // A quick tap may produce only one valid report.
        result = accepted = older = recent;
        pending = false;
        active = true;
        missing = true;
        return true;
      }
      if (active && !missing) {
        missing = true;
        result = accepted;
        return true;
      }
      active = missing = false;
      return false;
    }

    missing = false;
    if (!active) {
      if (!pending) {
        recent = sample;
        pending = true;
        unsettled = false;
        return false;
      }
      const bool close = within(sample.x, recent.x, 28) && within(sample.y, recent.y, 28);
      if (!close && !unsettled) {
        recent = sample;
        unsettled = true;
        return false;
      }
      pending = false;
      active = true;
      older = recent = accepted = result = sample;
      return true;
    }

    result = accepted = {median(older.x, recent.x, sample.x),
                         median(older.y, recent.y, sample.y)};
    older = recent;
    recent = sample;
    return true;
  }

private:
  static bool within(int a, int b, int radius) { return a - b <= radius && b - a <= radius; }

  static int16_t median(int16_t a, int16_t b, int16_t c) {
    if (a > b) { const int16_t saved = a; a = b; b = saved; }
    return c < a ? a : (c > b ? b : c);
  }

  CatTouchPoint older{}, recent{}, accepted{};
  bool pending = false, active = false, missing = false, unsettled = false;
};
