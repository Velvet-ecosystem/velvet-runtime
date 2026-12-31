/* Desktop fixture harness only. Deliberately holds the full reference reply. */
#include "cr7_sender.h"
#include <stdio.h>

static unsigned char ref[3378], scratch[3378];
struct state { size_t offset, count, payload, stop; };

static int compare(void *ctx, const unsigned char *buf, size_t n) {
    struct state *s = ctx;
    ++s->count;
    if (s->count == s->stop || !n || n > s->payload || n > sizeof ref - s->offset ||
        memcmp(buf, ref + s->offset, n)) return 1;
    s->offset += n;
    return 0;
}

int main(void) {
    if (fread(ref, 1, sizeof ref, stdin) != sizeof ref || getchar() != EOF) return 1;
    for (size_t p = 1; p <= sizeof ref; ++p) {
        struct state s = {0, 0, p, 0};
        if (cr7_send_reply(ref+5, 64, ref+69, 3309, scratch, p, compare, &s) ||
            s.offset != sizeof ref || s.count != (sizeof ref + p - 1) / p) return 2;
    }
    struct state s = {0, 0, 20, 2};
    if (cr7_send_reply(ref+5, 64, ref+69, 3309, scratch, 20, compare, &s) != -2 ||
        s.count != 2 || s.offset != 20) return 3;
    if (cr7_send_reply(ref+5, 64, ref+69, 3308, scratch, 20, compare, &s) != -1 ||
        cr7_send_reply(ref+5, 64, ref+69, 3309, scratch, 0, compare, &s) != -1) return 4;
    ref[5] = '!';
    if (cr7_send_reply(ref+5, 64, ref+69, 3309, scratch, 20, compare, &s) != -1 ||
        s.count != 2) return 5;
    puts("CR7 sender OK across all 3378 payload sizes and error cases");
    return 0;
}
