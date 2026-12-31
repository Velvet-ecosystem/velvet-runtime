#ifndef VELVET_CR7_SENDER_H
#define VELVET_CR7_SENDER_H
#include <stddef.h>
#include <string.h>

/* CR6 framing only. Inputs and caller-owned scratch must be disjoint.
 * The sink consumes each chunk synchronously and returns zero on success.
 * On failure discard the entire record, including earlier chunks. */
typedef int (*cr7_sink)(void *, const unsigned char *, size_t);

static inline int cr7_send_reply(const unsigned char *nonce, size_t nonce_len,
                                 const unsigned char *sig, size_t sig_len,
                                 unsigned char *scratch, size_t payload,
                                 cr7_sink sink, void *context) {
    if (!nonce || nonce_len != 64 || !sig || sig_len != 3309 ||
        !scratch || !payload || payload > 3378 || !sink) return -1;
    for (size_t i = 0; i < nonce_len; ++i) {
        unsigned char c = nonce[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return -1;
    }
    static const unsigned char prefix[] = "VCR6R";
    const unsigned char *parts[] = {prefix, nonce, sig};
    const size_t sizes[] = {sizeof prefix - 1, nonce_len, sig_len};
    size_t used = 0;
    for (size_t p = 0; p < 3; ++p) {
        size_t offset = 0;
        while (offset < sizes[p]) {
            size_t n = sizes[p] - offset;
            if (n > payload - used) n = payload - used;
            memcpy(scratch + used, parts[p] + offset, n);
            offset += n;
            used += n;
            if (used == payload) {
                if (sink(context, scratch, used)) return -2;
                used = 0;
            }
        }
    }
    if (used && sink(context, scratch, used)) return -2;
    return 0;
}
#endif
