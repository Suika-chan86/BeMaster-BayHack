#pragma once
#include <stdint.h>
namespace hand {
// Wire frames always have six slots. Only present IDs can be read and only
// ACTIVE IDs can appear in a SYNC_WRITE, including emergency release.
#if defined(BM_RIGHT_SINGLE_THUMB) && (defined(BM_RIGHT_PAIR) || defined(BM_SCORE_BENCH))
#error "Choose exactly one right-hand layout"
#elif defined(BM_RIGHT_SINGLE_THUMB)
constexpr int COUNT = 5;
constexpr uint8_t ACTIVE = 0x13;
constexpr const char *CAPS = "BM5R2 50";
#else
constexpr int COUNT = 6;
constexpr uint8_t ACTIVE = 0x33;
#if defined(BM_SCORE_BENCH) && defined(BM_RIGHT_PAIR)
constexpr const char *CAPS = "BM6R 50";
#elif defined(BM_SCORE_BENCH)
constexpr const char *CAPS = "BM6L 50";
#elif defined(BM_RIGHT_PAIR)
constexpr const char *CAPS = "BM4R2 50";
#else
constexpr const char *CAPS = "BM4L2 50";
#endif
#endif
#ifdef BM_RIGHT_PAIR
// R5 and R6 are separate joints. Both can share a frame without coupling.
constexpr bool PAIRED_THUMB = false;
#else
constexpr bool PAIRED_THUMB = COUNT==6;
#endif
constexpr bool driven(int index) { return index>=0 && index<COUNT && (ACTIVE & (1u<<index)); }
static_assert((ACTIVE>>COUNT)==0 && !(ACTIVE & 0x0C), "invalid actuator mask");
} // namespace hand
