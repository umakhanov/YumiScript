/* No big-integer type in C or libc: a hand-written base-10^9 limb array (multiply by a small int). */
#include <stdio.h>
#include <string.h>

#define MAXLIMBS 400

static int fact(int n, unsigned int *limbs) {
    int len = 1;
    limbs[0] = 1;
    for (unsigned long long i = 2; i <= (unsigned long long)n; i++) {
        unsigned long long carry = 0;
        for (int k = 0; k < len; k++) {
            unsigned long long v = (unsigned long long)limbs[k] * i + carry;
            limbs[k] = (unsigned int)(v % 1000000000ULL);
            carry = v / 1000000000ULL;
        }
        while (carry > 0) {
            limbs[len++] = (unsigned int)(carry % 1000000000ULL);
            carry /= 1000000000ULL;
        }
    }
    return len;
}

static void to_string(const unsigned int *limbs, int len, char *out) {
    int pos = sprintf(out, "%u", limbs[len - 1]);
    for (int k = len - 2; k >= 0; k--) pos += sprintf(out + pos, "%09u", limbs[k]);
}

static void run(void) {
    static unsigned int limbs[MAXLIMBS];
    static char s[MAXLIMBS * 9 + 1];
    for (int rep = 0; rep < 20; rep++) {
        int len = fact(1000, limbs);
        to_string(limbs, len, s);
    }
    size_t n = strlen(s);
    int digit_sum = 0;
    for (size_t i = 0; i < n; i++) digit_sum += s[i] - 48;
    printf("%zu %d %.5s %s\n", n, digit_sum, s, s + n - 5);
}

int main(void) {
    run();
    return 0;
}
