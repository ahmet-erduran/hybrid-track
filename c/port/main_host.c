/* PC'de kart programini denemek icin: ht_port_write -> stdout. */
#include <stdio.h>

#include "ht_mcu_bench.h"

void ht_port_write(const char *s) { fputs(s, stdout); }

int main(void) { return ht_mcu_bench_run(0, 20); }
