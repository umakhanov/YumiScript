#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void run(void) {
    const char *path = "/tmp/cross050_files.dat";
    size_t cap = 6 * 1024 * 1024, len = 0;
    char *text = malloc(cap);
    for (int i = 0; i < 100000; i++)
        len += (size_t)sprintf(text + len, "row %d abcdefghijklmnopqrstuvwxyz0123456789ABCD\n", i);
    FILE *f = fopen(path, "wb");
    fwrite(text, 1, len, f);
    fclose(f);
    f = fopen(path, "rb");
    char *back = malloc(cap);
    size_t n = fread(back, 1, cap, f);
    fclose(f);
    size_t lines = 1;
    for (size_t i = 0; i < n; i++)
        if (back[i] == '\n') lines++;
    printf("%zu %zu %s\n", n, lines, (n == len && memcmp(back, text, len) == 0) ? "true" : "false");
    free(text);
    free(back);
}

int main(void) {
    run();
    return 0;
}
