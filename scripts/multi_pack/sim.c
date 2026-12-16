/* Monte Carlo without-replacement draw simulator for per-set book breakeven. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static uint64_t xorshift64star(uint64_t *s) {
  uint64_t x = *s;
  x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
  *s = x;
  return x * 2685821657736338717ULL;
}
double simulate_hits(const int64_t *values, int m, int n, int trials, uint64_t seed, int64_t threshold) {
  if (m < n || n <= 0 || trials <= 0 || m <= 0) return -1.0;
  int64_t *tmp = (int64_t*)malloc(sizeof(int64_t) * (size_t)m);
  if (!tmp) return -1.0;
  uint64_t rng = seed ? seed : 88172645463325252ULL;
  int hits = 0;
  for (int t = 0; t < trials; t++) {
    memcpy(tmp, values, sizeof(int64_t) * (size_t)m);
    int64_t sum = 0;
    for (int i = 0; i < n; i++) {
      int j = i + (int)(xorshift64star(&rng) % (uint64_t)(m - i));
      int64_t v = tmp[j]; tmp[j] = tmp[i]; tmp[i] = v;
      sum += v;
    }
    if (sum >= threshold) hits++;
  }
  free(tmp);
  return (double)hits / (double)trials;
}
