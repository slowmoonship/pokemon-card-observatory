/* Without-replacement draw simulator returning base reference-value sums.
 * Same xorshift64* stream and partial Fisher-Yates as sim.c, extended to emit
 * per-trial sums (in USD cents) so exact payout/profit statistics can be built
 * with integer arithmetic for multiple buyback rates. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static uint64_t xorshift64star(uint64_t *s) {
  uint64_t x = *s;
  x ^= x >> 12;
  x ^= x << 25;
  x ^= x >> 27;
  *s = x;
  return x * 2685821657736338717ULL;
}

int simulate_base_sums(const int64_t *values, int m, int n, int trials,
                       uint64_t seed, int64_t *out_sums) {
  if (m < n || n <= 0 || trials <= 0 || m <= 0) return -1;
  int64_t *tmp = (int64_t *)malloc(sizeof(int64_t) * (size_t)m);
  if (!tmp) return -2;
  uint64_t rng = seed ? seed : 88172645463325252ULL;
  for (int t = 0; t < trials; t++) {
    memcpy(tmp, values, sizeof(int64_t) * (size_t)m);
    int64_t sum = 0;
    for (int i = 0; i < n; i++) {
      int j = i + (int)(xorshift64star(&rng) % (uint64_t)(m - i));
      int64_t v = tmp[j];
      tmp[j] = tmp[i];
      tmp[i] = v;
      sum += v;
    }
    out_sums[t] = sum;
  }
  free(tmp);
  return 0;
}
