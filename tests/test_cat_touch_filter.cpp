#include "../hardware/tamapoke-cat-lite/cat_touch_filter.h"
#include <cassert>

int main() {
  CatTouchFilter filter;
  CatTouchPoint out{};
  const CatTouchPoint center{233, 233};
  const CatTouchPoint bad{233, 18};

  assert(!filter.update(true, bad, out));
  assert(!filter.update(true, center, out));
  assert(filter.update(true, {235, 230}, out) && out.y == 230);
  assert(filter.update(true, bad, out) && out.y == 230);
  assert(filter.update(false, {}, out) && out.y == 230);
  assert(!filter.update(false, {}, out));

  assert(!filter.update(true, {57, 314}, out));
  assert(filter.update(false, {}, out) && out.x == 57 && out.y == 314);
  assert(!filter.update(false, {}, out));

  assert(!filter.update(true, {60, 130}, out));
  assert(filter.update(true, {64, 130}, out));
  assert(filter.update(true, {84, 131}, out) && out.x == 64);
  assert(filter.update(true, {106, 131}, out) && out.x == 84);
  assert(filter.update(true, {135, 132}, out) && out.x == 106);
}
