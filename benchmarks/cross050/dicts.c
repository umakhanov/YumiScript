/* No hash map in libc: a small open-addressing table (FNV-1a, linear probing, load <= 0.5, grows by doubling). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char *key; long long val; } Entry;
typedef struct { Entry *slots; size_t cap, len; } Map;

static unsigned long long fnv(const char *s) {
    unsigned long long h = 1469598103934665603ULL;
    while (*s) { h ^= (unsigned char)*s++; h *= 1099511628211ULL; }
    return h;
}

static void map_put(Map *m, char *key, long long val);

static void map_grow(Map *m) {
    Entry *old = m->slots;
    size_t oldcap = m->cap;
    m->cap = oldcap ? oldcap * 2 : 1024;
    m->slots = calloc(m->cap, sizeof(Entry));
    m->len = 0;
    for (size_t i = 0; i < oldcap; i++)
        if (old[i].key) map_put(m, old[i].key, old[i].val);
    free(old);
}

static void map_put(Map *m, char *key, long long val) {
    if ((m->len + 1) * 2 > m->cap) map_grow(m);
    size_t i = fnv(key) & (m->cap - 1);
    while (m->slots[i].key) {
        if (strcmp(m->slots[i].key, key) == 0) { m->slots[i].val = val; free(key); return; }
        i = (i + 1) & (m->cap - 1);
    }
    m->slots[i].key = key;
    m->slots[i].val = val;
    m->len++;
}

static long long map_get(const Map *m, const char *key) {
    size_t i = fnv(key) & (m->cap - 1);
    while (m->slots[i].key) {
        if (strcmp(m->slots[i].key, key) == 0) return m->slots[i].val;
        i = (i + 1) & (m->cap - 1);
    }
    return 0;
}

static void run(void) {
    Map m = {0, 0, 0};
    char buf[32];
    for (long long i = 0; i < 200000; i++) {
        snprintf(buf, sizeof buf, "%lld", i);
        map_put(&m, strdup(buf), i * 3);
    }
    long long total = 0;
    for (long long i = 0; i < 200000; i++) {
        snprintf(buf, sizeof buf, "%lld", i);
        total += map_get(&m, buf);
    }
    printf("%lld %zu\n", total, m.len);
}

int main(void) {
    run();
    return 0;
}
